from __future__ import annotations

import logging
from dataclasses import dataclass, replace

from app.application.reporting import (
    build_report_facts,
    normalize_report_text,
    period_bounds,
    render_report_template,
)
from app.domain.models import (
    CredentialError,
    ExtractionContext,
    Intent,
    ProviderError,
    SheetError,
)
from app.domain.ports import (
    Clock,
    CredentialStore,
    Extractor,
    SheetRepository,
    Transcriber,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProcessOutcome:
    status: str
    message: str


@dataclass(frozen=True)
class ReportOutcome:
    text: str


class TranscriberRouter:
    def __init__(self, transcribers: dict[str, Transcriber], order: list[str]):
        self._transcribers = transcribers
        self._order = order

    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        content_type: str,
        preferred_provider: str | None = None,
        gemini_api_key: str | None = None,
    ) -> tuple[str, str]:
        order = [preferred_provider] if preferred_provider in self._transcribers else []
        order.extend(name for name in self._order if name in self._transcribers)
        errors: list[str] = []
        for name in dict.fromkeys(order):
            transcriber = self._transcribers[name]
            try:
                text = await transcriber.transcribe(
                    audio,
                    filename,
                    content_type,
                    api_key=gemini_api_key if name == "gemini" else None,
                )
                if text and text.strip():
                    return text.strip(), name
                errors.append(f"{name}: empty transcript")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {exc}")
                logger.warning("transcriber %s failed: %s", name, exc)
        raise ProviderError("no transcriber could process the audio: " + "; ".join(errors))


class ProcessVoiceUseCase:
    def __init__(
        self,
        transcribers: TranscriberRouter,
        extractor: Extractor,
        sheets: SheetRepository,
        store: CredentialStore,
        clock: Clock,
        default_currency: str = "USD",
    ):
        self._transcribers = transcribers
        self._extractor = extractor
        self._sheets = sheets
        self._store = store
        self._clock = clock
        self._default_currency = default_currency

    async def handle_text(
        self,
        chat_id: int,
        user_id: int,
        update_id: int,
        text: str,
    ) -> ProcessOutcome:
        return await self._process(chat_id, user_id, update_id, text=text)

    async def handle_audio(
        self,
        chat_id: int,
        user_id: int,
        update_id: int,
        audio: bytes,
        filename: str,
        content_type: str,
        preferred_provider: str | None = None,
    ) -> ProcessOutcome:
        return await self._process(
            chat_id,
            user_id,
            update_id,
            audio=audio,
            filename=filename,
            content_type=content_type,
            preferred_provider=preferred_provider,
        )

    async def _process(
        self,
        chat_id: int,
        user_id: int,
        update_id: int,
        text: str | None = None,
        audio: bytes | None = None,
        filename: str = "",
        content_type: str = "",
        preferred_provider: str | None = None,
    ) -> ProcessOutcome:
        try:
            if not await self._store.mark_processed(chat_id, update_id):
                return ProcessOutcome("duplicate", "I already processed that update.")

            connection = await self._store.get_connection(chat_id)
            if connection is None:
                return ProcessOutcome(
                    "needs_onboarding",
                    "Connect your own Google Sheet and Gemini key first. Send /start to open the setup page.",
                )

            transcription_text = text
            if audio is not None:
                transcription_text, _provider = await self._transcribers.transcribe(
                    audio,
                    filename,
                    content_type,
                    preferred_provider=preferred_provider or connection.voice_provider,
                    gemini_api_key=connection.gemini_api_key,
                )
            if not transcription_text or not transcription_text.strip():
                return ProcessOutcome("error", "I couldn't read that. Try a clearer voice note or send text.")

            context = ExtractionContext(
                chat_id=chat_id,
                user_id=user_id,
                now=self._clock.now(),
                default_currency=self._default_currency,
            )
            result = await self._extractor.extract(
                transcription_text,
                context,
                api_key=connection.gemini_api_key,
            )
            if result.intent is Intent.NOT_EXPENSE:
                return ProcessOutcome("not_expense", result.reply or "That doesn't look like a purchase.")
            if result.intent is Intent.CLARIFY:
                missing = ", ".join(result.missing) if result.missing else "details"
                return ProcessOutcome("clarify", result.reply or f"I need a bit more info: {missing}.")

            now = self._clock.now()
            for index, expense in enumerate(result.expenses):
                enriched = replace(
                    expense,
                    chat_id=chat_id,
                    user_id=user_id,
                    update_id=update_id,
                    timestamp=now,
                    raw_text=transcription_text if index == 0 else "",
                )
                await self._sheets.append_expense(connection, enriched)

            lines = [f"Saved {len(result.expenses)} expense(s):"]
            for expense in result.expenses:
                merchant = expense.merchant or expense.description or "expense"
                lines.append(
                    f"- ${expense.amount:.2f} {expense.currency} — {merchant} — "
                    f"{expense.category} — {expense.purchase_date.isoformat()}"
                )
            lines.append("Use /report week for a summary.")
            return ProcessOutcome("logged", "\n".join(lines))
        except (CredentialError, SheetError) as exc:
            logger.warning("processing failed for chat %s: %s", chat_id, exc)
            await self._safe_release(chat_id, update_id)
            if isinstance(exc, CredentialError):
                return ProcessOutcome("needs_onboarding", "Your saved connection needs attention. Send /start to reconnect.")
            return ProcessOutcome("error", "I couldn't save that. Try again in a moment.")
        except ProviderError as exc:
            logger.warning("provider failed for chat %s: %s", chat_id, exc)
            await self._safe_release(chat_id, update_id)
            return ProcessOutcome("error", "The voice/model service is unavailable. Try again or send text.")
        except Exception:
            logger.exception("unexpected processing failure for chat %s", chat_id)
            await self._safe_release(chat_id, update_id)
            return ProcessOutcome("error", "Something went wrong. Try again.")

    async def _safe_release(self, chat_id: int, update_id: int) -> None:
        try:
            await self._store.release_processed(chat_id, update_id)
        except Exception:  # noqa: BLE001
            logger.warning("could not release processed update %s/%s", chat_id, update_id)


class ReportUseCase:
    def __init__(
        self,
        sheets: SheetRepository,
        store: CredentialStore,
        narrator,
        clock: Clock,
    ):
        self._sheets = sheets
        self._store = store
        self._narrator = narrator
        self._clock = clock

    async def generate(self, chat_id: int, period: str = "week") -> ReportOutcome:
        try:
            connection = await self._store.get_connection(chat_id)
            if connection is None:
                return ReportOutcome("Connect your own Google Sheet first. Send /start to open setup.")
            expenses = await self._sheets.read_expenses(
                connection,
                *period_bounds(period, self._clock.now()),
            )
            facts = build_report_facts(period, expenses, self._clock.now())
            if facts.count == 0:
                text = render_report_template(facts)
            else:
                try:
                    text = await self._narrator.generate(
                        facts,
                        api_key=connection.gemini_api_key,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("report narrator failed: %s", exc)
                    text = render_report_template(facts)
                text = normalize_report_text(text, facts)
                if len(text.strip()) < 100:
                    logger.warning("report text too short; using template")
                    text = render_report_template(facts)
            return ReportOutcome(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("report failed for chat %s: %s", chat_id, exc)
            return ReportOutcome("I couldn't build your report right now. Try again shortly.")
