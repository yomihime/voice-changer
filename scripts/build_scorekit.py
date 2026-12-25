"""Build a portable, source-only Voice Score Kit from an explicit file list."""
import argparse
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1] / "scoring"
SOURCES = ("score_web.py", "ScoreGUI.bat", "web/page.html", "web/style.css",
           "web/display.js", "web/form.html", "web/input.js", "web/lang.js",
           "__init__.py", "test_protocol.py", "score_mac.py", "score_kit.py",
           "score_voice.py", "score_hybrid.py", "score_continuity.py")
REFERENCE = ("voice_reference.py", "requirements-target.txt", *(
    "reference_rvc/" + name for name in (
        "__init__.py", "NOTICE.md", "attentions.py", "commons.py", "modules.py", "models.py",
        "rmvpe.py", "transforms.py", "SynthesizerTrnMs768NSFsid_ONNX.py",
    )
))
GUIDES = ("README.md", "README.zh-CN.md", "README.en.md", "requirements.txt", "Score.bat",
          "requirements-reference.txt", "PROTOCOL.md", "PROTOCOL.zh-CN.md", "PROTOCOL.en.md")


def build(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    inputs = [ROOT / name for name in ("LICENSE", *SOURCES, *GUIDES, *REFERENCE)]
    if (ROOT / "LICENSE").read_text(encoding="utf8") != (ROOT.parent / "LICENSE").read_text(encoding="utf8"):
        raise ValueError("Check the scoring license against the project license")
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as archive:
        for path in inputs:
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"Expected a regular source file: {path}")
            archive.write(path, path.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() or len(archive.namelist()) != len(inputs):
            raise ValueError("Invalid score kit")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(build(parser.parse_args().output))
