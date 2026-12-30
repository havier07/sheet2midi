"""Small standalone entry point. Only HOMR's environment needs its dependencies."""
import sys
from pathlib import Path


def infer(source: Path) -> None:
    # Call the recognizer directly. homr.main.main also downloads missing weights
    # and parses the parent application's arguments.
    from homr.main import ProcessingConfig, XmlGeneratorArguments, process_image

    config = ProcessingConfig(enable_debug=False, enable_cache=False,
                              write_staff_positions=False, read_staff_positions=False,
                              selected_staff=-1, transformer_use_gpu=False,
                              segnet_use_gpu=False, coreml_encoder=False, title_detection=False)
    process_image(str(source), config, XmlGeneratorArguments())


if __name__ == "__main__":
    infer(Path(sys.argv[1]))
