#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.infrastructure.providers.cloudflare import CloudflareTranscriber
from app.infrastructure.providers.gemini import GeminiTranscriber
from app.infrastructure.providers.groq import GroqTranscriber
from app.infrastructure.providers.nemotron import NemotronTranscriber


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", type=Path)
    parser.add_argument("--gemini-key", required=True)
    parser.add_argument("--cloudflare-account-id")
    parser.add_argument("--cloudflare-api-token")
    parser.add_argument("--groq-api-key")
    parser.add_argument("--nemotron-api-key")
    parser.add_argument("--content-type", default="audio/ogg")
    args = parser.parse_args()

    audio = args.audio.read_bytes()
    filename = args.audio.name
    async with httpx.AsyncClient(timeout=120) as http:
        candidates = [("gemini", GeminiTranscriber(http))]
        if args.cloudflare_account_id and args.cloudflare_api_token:
            candidates.append(
                (
                    "cloudflare",
                    CloudflareTranscriber(
                        args.cloudflare_account_id,
                        args.cloudflare_api_token,
                        http,
                    ),
                )
            )
        if args.groq_api_key:
            candidates.append(("groq", GroqTranscriber(args.groq_api_key, http)))
        if args.nemotron_api_key:
            candidates.append(
                ("nemotron", NemotronTranscriber(args.nemotron_api_key, http))
            )

        for name, transcriber in candidates:
            started = time.perf_counter()
            try:
                text = await transcriber.transcribe(
                    audio,
                    filename,
                    args.content_type,
                    api_key=args.gemini_key if name == "gemini" else None,
                )
                latency = time.perf_counter() - started
                preview = " ".join(text.split())[:200]
                print(f"{name}: OK in {latency:.2f}s, {len(text)} chars\n  {preview}\n")
            except Exception as exc:  # noqa: BLE001
                latency = time.perf_counter() - started
                print(f"{name}: FAILED after {latency:.2f}s: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
