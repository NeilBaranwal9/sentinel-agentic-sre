import logging
import sys


def configure_logging(service_name: str, level: str = "INFO") -> logging.Logger:
    """Configure structured console logging for a microservice."""
    logger = logging.getLogger(service_name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            fmt=f"%(asctime)s | %(levelname)s | {service_name} | %(name)s | %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger
