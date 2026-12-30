import argparse
import asyncio
import logging
import signal
import sys

from repopilot_shared import GitHubAppAuth, LLMGatewayClient, MongoRunStore, get_settings

from repopilot_worker.consumer import SQSJobConsumer
from repopilot_worker.processor import JobProcessor

logger = logging.getLogger(__name__)


def get_worker_info() -> dict[str, str]:
    settings = get_settings()
    return {"service": "repopilot-worker", "env": settings.app_env}


async def run_worker(*, once: bool = False) -> None:
    settings = get_settings()
    run_store = MongoRunStore(settings.mongodb_uri, settings.mongodb_db)
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await run_store.ensure_indexes()
        github_auth = GitHubAppAuth(
            app_id=settings.github_app_id,
            private_key_pem=settings.load_github_private_key(),
            api_base_url=settings.github_api_base_url,
        )
        llm_client = LLMGatewayClient(
            base_url=settings.llm_gateway_base_url,
            api_key=settings.llm_gateway_api_key,
            default_model=settings.llm_default_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
        processor = JobProcessor(
            settings=settings,
            run_store=run_store,
            github_auth=github_auth,
            llm_client=llm_client,
        )
        consumer = SQSJobConsumer(settings=settings, processor=processor)

        if once:
            processed = await consumer.poll_once()
            logger.info("Worker completed single poll (processed=%s)", processed)
        else:
            logger.info("Starting RepoPilot SQS worker loop")
            await consumer.run_forever(stop_event=stop_event)
    finally:
        await run_store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RepoPilot SQS Worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Poll and process at most one SQS message, then exit.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        asyncio.run(run_worker(once=args.once))
        return 0
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
