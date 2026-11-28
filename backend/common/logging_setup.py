import logging
import sys


def setup_logging(service_name: str, level: str = "INFO") -> None:
    logging.basicConfig(
        level=level,
        stream=sys.stdout,
        format=f"%(asctime)s %(levelname)s {service_name} %(name)s: %(message)s",
        force=True,
    )
