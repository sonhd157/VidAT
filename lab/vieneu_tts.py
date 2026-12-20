"""Đọc nhiều đoạn bằng VieNeu-TTS v3 Turbo (offline, CPU). Chạy bằng venv-vieneu (Python 3.12):

    venv-vieneu\\Scripts\\python.exe -I -X utf8 vieneu_tts.py batch.json

batch.json: {"voice": "Thiện Minh", "items": [{"text": "...", "out": "E:/.../s0.wav"}, ...]}
In ra "OK <out>" cho mỗi file, mã thoát khác 0 nếu lỗi.
"""
import json
import os
import sys

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def main() -> int:
    batch = json.load(open(sys.argv[1], encoding="utf-8"))
    from vieneu import Vieneu

    tts = Vieneu()
    voice = batch.get("voice") or None
    ref = batch.get("ref_audio") or None  # giọng nhân bản từ đoạn ghi âm (cần sự đồng ý của chủ giọng)
    names = {name for _, name in tts.list_preset_voices()}
    if ref:
        voice = None
    if voice and voice not in names:
        print(f"ERR giọng '{voice}' không có. Có: {', '.join(sorted(names))}", flush=True)
        return 2
    for item in batch["items"]:
        audio = tts.infer(item["text"], ref_audio=ref) if ref else tts.infer(item["text"], voice=voice)
        tts.save(audio, item["out"])
        print(f"OK {item['out']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
