"""Private F5-TTS worker.

The adapter starts this file with the interpreter that actually has `f5_tts`
installed, then exchanges one JSON line per request. Keeping the model in its own
process means `src` needs no knowledge of F5, torch versions or CUDA.

stdin : {"op":"warm"} or
        {"op":"say","text":...,"ref_file":...,"ref_text":...,"out":...,
         "speed":1.0,"nfe":32,"cfg":2.0,"device":"cuda","model":"F5TTS_v1_Base"}
stdout: {"ok":true,...} / {"ok":false,"error":"..."}
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import traceback


def reply(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    model = None
    model_name = None
    current_device = None

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as error:
            reply({"ok": False, "error": f"bad request: {error}"})
            continue

        op = request.get("op", "say")
        try:
            if op == "warm":
                model, model_name, current_device = ensure(
                    model, model_name, current_device, request
                )
                reply({"ok": True, "device": current_device})
                continue
            if op == "shutdown":
                reply({"ok": True})
                return 0
            if op != "say":
                reply({"ok": False, "error": f"unknown op {op!r}"})
                continue

            model, model_name, current_device = ensure(
                model, model_name, current_device, request
            )
            out = str(request["out"])
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with contextlib.redirect_stdout(sys.stderr):
                model.infer(
                    ref_file=str(request["ref_file"]),
                    ref_text=str(request["ref_text"]),
                    gen_text=str(request["text"]),
                    file_wave=out,
                    cfg_strength=float(request.get("cfg", 2.0)),
                    nfe_step=int(request.get("nfe", 32)),
                    speed=float(request.get("speed", 1.0)),
                    show_info=print,
                )
            if not os.path.isfile(out) or os.path.getsize(out) == 0:
                raise RuntimeError("F5 produced no audio")
            reply({"ok": True, "path": out})
        except Exception as error:
            reply(
                {
                    "ok": False,
                    "error": f"{type(error).__name__}: {error}",
                    "trace": traceback.format_exc(limit=4),
                }
            )
    return 0


def ensure(model, model_name, current_device, request):
    name = str(request.get("model") or "F5TTS_v1_Base")
    device = str(request.get("device") or "cuda")
    if model is None or name != model_name or device != current_device:
        with contextlib.redirect_stdout(sys.stderr):
            from f5_tts.api import F5TTS

            model = F5TTS(model=name, device=device)
        model_name, current_device = name, device
    return model, model_name, current_device


if __name__ == "__main__":
    raise SystemExit(main())
