from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.application.use_cases import (
    ProcessVoiceUseCase,
    ReportUseCase,
    TranscriberRouter,
)
from app.domain.models import (
    Expense,
    ExtractionContext,
    ExtractionResult,
    Intent,
    UserConnection,
)


class FakeStore:
    def __init__(self) -> None:
        self.connections: dict[int, UserConnection] = {}
        self.processed: set[tuple[int, int]] = set()

    async def get_connection(self, chat_id: int) -> UserConnection | None:
        return self.connections.get(chat_id)

    async def save_connection(self, connection: UserConnection) -> None:
        self.connections[connection.chat_id] = connection

    async def delete_connection(self, chat_id: int) -> None:
        self.connections.pop(chat_id, None)

    async def mark_processed(self, chat_id: int, update_id: int) -> bool:
        key = (chat_id, update_id)
        if key in self.processed:
            return False
        self.processed.add(key)
        return True

    async def release_processed(self, chat_id: int, update_id: int) -> None:
        self.processed.discard((chat_id, update_id))


class FakeSheets:
    def __init__(self, expenses: list[Expense] | None = None) -> None:
        self.appended: list[Expense] = []
        self.expenses = expenses or []

    async def verify_sheet(self, spreadsheet_id: str, refresh_token: str) -> str:
        return "Test sheet"

    async def append_expense(self, connection: UserConnection, expense: Expense) -> None:
        self.appended.append(expense)

    async def read_expenses(self, connection: UserConnection, start: date, end: date) -> list[Expense]:
        return [item for item in self.expenses if start <= item.purchase_date <= end]


class FakeClock:
    def now(self) -> datetime:
        return datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


class FakeTranscriber:
    name = "fake"

    def __init__(self, text: str = "Coffee 4.50") -> None:
        self.text = text

    async def transcribe(self, audio: bytes, filename: str, content_type: str, api_key: str | None = None) -> str:
        return self.text


class FakeExtractor:
    name = "fake"

    def __init__(self, result: ExtractionResult) -> None:
        self.result = result

    async def extract(self, text: str, context: ExtractionContext, api_key: str) -> ExtractionResult:
        return self.result


def expense_result() -> ExtractionResult:
    return ExtractionResult(
        intent=Intent.EXPENSE,
        expenses=(
            Expense(
                amount=Decimal("4.50"),
                currency="USD",
                merchant="Starbucks",
                description="latte",
                purchase_date=date(2026, 12, 19),
                category="Food & Dining",
                confidence=0.9,
            ),
        ),
    )


def connection() -> UserConnection:
    return UserConnection(
        chat_id=1,
        user_id=1,
        spreadsheet_id="sheet",
        google_refresh_token="refresh",
        gemini_api_key="key",
    )


def make_process(store: FakeStore, sheets: FakeSheets, extractor: FakeExtractor):
    transcribers = TranscriberRouter({"gemini": FakeTranscriber()}, ["gemini"])
    return ProcessVoiceUseCase(transcribers, extractor, sheets, store, FakeClock())


@pytest.mark.asyncio
async def test_text_is_appended_with_metadata() -> None:
    store = FakeStore()
    store.connections[1] = connection()
    sheets = FakeSheets()
    process = make_process(store, sheets, FakeExtractor(expense_result()))

    outcome = await process.handle_text(1, 1, 10, "Coffee 4.50")

    assert outcome.status == "logged"
    assert len(sheets.appended) == 1
    saved = sheets.appended[0]
    assert (saved.chat_id, saved.user_id, saved.update_id) == (1, 1, 10)
    assert saved.timestamp is not None


@pytest.mark.asyncio
async def test_duplicate_update_is_not_written_again() -> None:
    store = FakeStore()
    store.connections[1] = connection()
    sheets = FakeSheets()
    process = make_process(store, sheets, FakeExtractor(expense_result()))

    first = await process.handle_text(1, 1, 10, "Coffee 4.50")
    second = await process.handle_text(1, 1, 10, "Coffee 4.50")

    assert first.status == "logged"
    assert second.status == "duplicate"
    assert len(sheets.appended) == 1


@pytest.mark.asyncio
async def test_audio_uses_transcriber_before_extraction() -> None:
    store = FakeStore()
    store.connections[1] = connection()
    sheets = FakeSheets()
    process = make_process(store, sheets, FakeExtractor(expense_result()))

    outcome = await process.handle_audio(1, 1, 11, b"audio", "voice.ogg", "audio/ogg")

    assert outcome.status == "logged"
    assert len(sheets.appended) == 1


@pytest.mark.asyncio
async def test_not_expense_does_not_write() -> None:
    store = FakeStore()
    store.connections[1] = connection()
    sheets = FakeSheets()
    process = make_process(
        store,
        sheets,
        FakeExtractor(ExtractionResult(intent=Intent.NOT_EXPENSE, reply="Not a purchase.")),
    )

    outcome = await process.handle_text(1, 1, 12, "what time is it?")

    assert outcome.status == "not_expense"
    assert sheets.appended == []


@pytest.mark.asyncio
async def test_requires_onboarding() -> None:
    store = FakeStore()
    sheets = FakeSheets()
    process = make_process(store, sheets, FakeExtractor(expense_result()))

    outcome = await process.handle_text(2, 2, 13, "Coffee 4.50")

    assert outcome.status == "needs_onboarding"
    assert sheets.appended == []


@pytest.mark.asyncio
async def test_report_uses_narrator_and_falls_back() -> None:
    store = FakeStore()
    store.connections[1] = connection()
    sheets = FakeSheets(
        [
            Expense(
                amount=Decimal(10),
                currency="USD",
                merchant="A",
                description="a",
                purchase_date=date(2026, 12, 18),
                category="Food & Dining",
            )
        ]
    )

    class Narrator:
        name = "fake"

        async def generate(self, facts, language: str = "en", api_key: str = "") -> str:
            return "AI report with a full sentence long enough to pass the length check and include plenty of useful details for the reader."

    outcome = await ReportUseCase(sheets, store, Narrator(), FakeClock()).generate(1, "week")
    assert "AI report with a full sentence" in outcome.text

    class Failing:
        name = "bad"

        async def generate(self, facts, language: str = "en", api_key: str = "") -> str:
            raise RuntimeError("bad")

    fallback = await ReportUseCase(sheets, store, Failing(), FakeClock()).generate(1, "week")
    assert "$10.00" in fallback.text


@pytest.mark.asyncio
async def test_transcriber_falls_back_when_first_fails() -> None:
    class Broken:
        name = "broken"

        async def transcribe(self, audio: bytes, filename: str, content_type: str, api_key: str | None = None) -> str:
            raise RuntimeError("down")

    class Good:
        name = "good"

        async def transcribe(self, audio: bytes, filename: str, content_type: str, api_key: str | None = None) -> str:
            return "Bus 2.25"

    router = TranscriberRouter({"broken": Broken(), "good": Good()}, ["broken", "good"])
    text, provider = await router.transcribe(b"audio", "a.ogg", "audio/ogg")
    assert text == "Bus 2.25"
    assert provider == "good"


@pytest.mark.asyncio
async def test_short_report_falls_back_to_template() -> None:
    store = FakeStore()
    store.connections[1] = connection()
    sheets = FakeSheets(
        [
            Expense(
                amount=Decimal(10),
                currency="USD",
                merchant="A",
                description="a",
                purchase_date=date(2026, 12, 18),
                category="Food & Dining",
            )
        ]
    )

    class ShortNarrator:
        name = "short"

        async def generate(self, facts, language: str = "en", api_key: str = "") -> str:
            return "Here is your spending"

    outcome = await ReportUseCase(sheets, store, ShortNarrator(), FakeClock()).generate(1, "week")
    assert "Your week report" in outcome.text
    assert "Total: $10.00" in outcome.text
