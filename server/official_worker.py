"""Dedicated Official RVC process. Reuse only the common Worker transport and model host."""

from vcc_worker import main


if __name__ == "__main__":
    main("rvc-official")
