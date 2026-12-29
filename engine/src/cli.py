"""Command line entry point: the operator's half of the project.

The plugin only needs `serve`; the other commands exist so a user can prepare a
voice, diagnose an install and export a portable voice package without opening
the UI.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from . import PROTOCOL, __version__
from .backends import BackendError, create
from .config import Config, ConfigError
from .doctor import check as doctor_check
from .engine import EngineError, VoiceEngine
from .protocol import ProtocolError, exchange, probe
from .workspace import Workspace, WorkspaceError, export_voice, import_voice
from .training import build as build_dataset

LOGGER = logging.getLogger("dafiyu")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    parser = _parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        return int(args.run(args) or 0)
    except KeyboardInterrupt:
        return 130
    except (ConfigError, WorkspaceError, EngineError, BackendError, ProtocolError) as error:
        print(f"dafiyu: {error}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"dafiyu: command failed ({error.returncode}): {' '.join(error.cmd)}", file=sys.stderr)
        return error.returncode or 1
    except FileNotFoundError as error:
        print(f"dafiyu: {error}", file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    default_engine = os.environ.get("DAFIYU_ENGINE") or str(Path(__file__).resolve().parents[1])
    parser = argparse.ArgumentParser(
        prog="dafiyu",
        description="Local voice engine for DSH-dafiyu-voice (GPT-SoVITS).",
    )
    parser.add_argument("--engine", default=default_engine, help="engine project directory")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--version", action="version", version=f"dafiyu {__version__} (protocol {PROTOCOL})")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create the engine tree and config.json")
    init.set_defaults(run=_cmd_init)

    serve = commands.add_parser("serve", help="run the TCP daemon")
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--subtitle-port", type=int, default=None)
    serve.add_argument("--backend", default=None, help="adapter name under models/adapters")
    serve.add_argument("--backend-python", default=None, help="interpreter for that adapter")
    serve.add_argument("--device", choices=("cpu", "cuda"), default=None)
    serve.add_argument("--model", choices=("auto", "finetuned", "pretrained"), default=None)
    serve.add_argument("--voice", default=None)
    serve.add_argument("--parent-pid", type=int, default=None)
    serve.add_argument("--idle-timeout", type=float, default=0.0)
    serve.add_argument("--no-play", action="store_true")
    serve.add_argument("--no-warm", action="store_true")
    serve.set_defaults(run=_cmd_serve)

    say = commands.add_parser("say", help="synthesise one line (starts a local engine if needed)")
    say.add_argument("text", nargs="?", help="text to speak; stdin when omitted")
    say.add_argument("--lang", choices=("zh", "ja", "en", "auto"), default="auto")
    say.add_argument("--voice", default=None)
    say.add_argument("--out", default=None)
    say.add_argument("--display", default=None)
    say.add_argument("--volume", type=float, default=None)
    say.add_argument("--no-play", action="store_true")
    say.add_argument("--json", action="store_true")
    say.add_argument("--timeout", type=float, default=600.0)
    say.set_defaults(run=_cmd_say)

    status = commands.add_parser("status", help="show engine, backend and voice status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=_cmd_status)

    voices = commands.add_parser("voices", help="list installed voices")
    voices.add_argument("--json", action="store_true")
    voices.set_defaults(run=_cmd_voices)

    imported = commands.add_parser("import-voice", help="install a zero-shot voice from reference clips")
    imported.add_argument("id")
    imported.add_argument("--name", default="")
    imported.add_argument("--backend", default="gpt-sovits")
    imported.add_argument("--force", action="store_true")
    imported.add_argument(
        "--sample",
        action="append",
        nargs=3,
        metavar=("LANG", "AUDIO", "TEXT"),
        required=True,
        help="reference clip and its exact transcript (repeat for ja/en)",
    )
    imported.add_argument(
        "--weights",
        action="append",
        nargs=3,
        metavar=("VERSION", "GPT", "SOVITS"),
        default=[],
        help="fine-tuned GPT/SoVITS checkpoint pair (repeat per version)",
    )
    imported.set_defaults(run=_cmd_import)

    train = commands.add_parser("train", help="prepare and fine-tune a voice")
    train.add_argument("--voice", default=None)
    train.add_argument("--plan", default=None, help="segment plan JSON; builds the dataset first")
    train.add_argument("--dataset", default=None)
    train.add_argument("--backend", default=None, help="adapter name (default: from voice/config)")
    train.add_argument("--backend-root", default=None)
    train.add_argument("--python", default=None, help="interpreter with the adapter's training dependencies")
    train.add_argument("--epochs-s2", type=int, default=None,
                       help="default: v5turbo 2, v2 200")
    train.add_argument("--epochs-s1", type=int, default=None,
                       help="default: v5turbo 15, v2 30")
    train.add_argument("--batch", type=int, default=None,
                       help="default: v5turbo 1, v2 4")
    train.add_argument("--weights-version", choices=("v5turbo", "v2"), default=None,
                       help="GPT-SoVITS weights to produce (default: engine config.version)")
    train.add_argument("--lora-rank", type=int, default=32,
                       help="SoVITS LoRA rank for v5turbo")
    train.add_argument("--force", action="store_true")
    train.add_argument("--dry-run", action="store_true", help="write configs but do not train")
    train.set_defaults(run=_cmd_train)

    doctor = commands.add_parser("doctor", help="check environment, backend and voices")
    doctor.add_argument("--json", action="store_true")
    doctor.set_defaults(run=_cmd_doctor)

    exported = commands.add_parser(
        "export-voice",
        help="zip a portable voice (reference data + prepared model)",
    )
    exported.add_argument("voice", help="voice id to export")
    exported.add_argument("--out", default=None, help="directory or .zip path")
    exported.set_defaults(run=_cmd_export)

    return parser


# --------------------------------------------------------------------- commands


def _cmd_init(args) -> int:
    workspace = Workspace(args.engine).ensure()
    if not workspace.config_path.exists():
        workspace.save_config(Config())
    print(f"engine  {workspace.root}")
    print(f"config  {workspace.config_path}")
    print(f"voices  {workspace.voices_dir}")
    print(f"models  {workspace.models_dir}")
    print("next    dafiyu import-voice dafiyu --sample zh <ref.wav> \"<exact transcript>\"")
    return 0


def _cmd_serve(args) -> int:
    workspace = Workspace(args.engine).ensure()
    config = workspace.load_config()
    overrides = {}
    for field in ("port", "subtitle_port", "backend", "backend_python", "device", "model", "voice"):
        value = getattr(args, field)
        if value is not None:
            overrides[field] = value
    if args.no_play:
        overrides["play"] = False
    if overrides:
        config = dataclasses.replace(config, **overrides)
    engine = VoiceEngine(workspace.root, config)
    from .server import run

    return run(
        engine,
        config.port,
        warm=not args.no_warm,
        parent_pid=args.parent_pid,
        idle_timeout=args.idle_timeout,
    )


def _cmd_say(args) -> int:
    workspace = Workspace(args.engine).ensure()
    config = workspace.load_config()
    text = args.text if args.text is not None else sys.stdin.read()
    text = text.strip()
    if not text:
        raise EngineError("nothing to say: text is empty")
    payload = {
        "text": text,
        "display": args.display or text,
        "lang": args.lang,
        "out": args.out,
        "play": config.play and not args.no_play,
    }
    if args.voice:
        payload["voice"] = args.voice
    if args.volume is not None:
        payload["volume"] = args.volume

    if probe(config.port):
        reply = exchange(config.port, "speak", payload, timeout=args.timeout)
        if not reply.get("ok"):
            raise EngineError(str(reply.get("error") or "the voice engine refused the request"))
        _print_result(reply, args.json)
        return 0

    engine = VoiceEngine(workspace.root, config)
    engine.start()
    try:
        try:
            reply = engine.speak(payload)
        finally:
            if payload["play"]:
                engine.wait_playback(timeout=args.timeout)
    finally:
        engine.close()
    _print_result(reply, args.json)
    return 0


def _cmd_status(args) -> int:
    workspace = Workspace(args.engine)
    config = workspace.load_config()
    if probe(config.port):
        reply = exchange(config.port, "status", timeout=10)
        if not reply.get("ok"):
            raise EngineError(str(reply.get("error") or "status failed"))
    else:
        engine = VoiceEngine(workspace.root, config)
        try:
            reply = engine.status()
        finally:
            engine.close()
        reply["listening"] = False
    if args.json:
        _json(reply)
    else:
        _print_status(reply)
    return 0


def _cmd_voices(args) -> int:
    workspace = Workspace(args.engine).ensure()
    voices, errors = workspace.voices()
    if args.json:
        _json({"ok": True, "voices": [voice.to_dict() for voice in voices], "errors": errors})
        return 0
    if not voices:
        print(f"no voices under {workspace.voices_dir}")
    for voice in voices:
        ready = sum(1 for sample in voice.samples.values() if sample.exists)
        mark = "*" if voice.is_master else " "
        print(f"{mark} {voice.id:16} {voice.name:20} {ready}/{len(voice.samples)} refs  {voice.backend}")
    if voices:
        print("\n* master voice: used when config.json selects nothing")
    for error in errors:
        print(f"! {error}", file=sys.stderr)
    return 0 if not errors else 1


def _cmd_import(args) -> int:
    workspace = Workspace(args.engine).ensure()
    samples = {}
    for lang, audio, text in args.sample:
        samples[lang] = (audio, text)
    weights = {version: (gpt, sovits) for version, gpt, sovits in args.weights}
    voice = import_voice(
        workspace,
        args.id,
        args.name or args.id,
        samples,
        backend=args.backend,
        force=args.force,
        weights=weights,
    )
    print(f"voice   {voice.id} ({voice.name})")
    print(f"root    {voice.root}")
    for lang, sample in voice.samples.items():
        print(f"  {lang}: {sample.audio}  {sample.text}")
    for version, pair in voice.weights.items():
        print(f"  weights {version}: {pair['gpt']}  {pair['sovits']}")
    print("next    dafiyu train --voice %s --dry-run" % voice.id)
    return 0


def _cmd_train(args) -> int:
    workspace = Workspace(args.engine).ensure()
    config = workspace.load_config()
    voice_id = args.voice or config.voice
    try:
        voice = workspace.voice(voice_id)
    except WorkspaceError as error:
        raise WorkspaceError(f"voice must be imported before training: {error}") from error
    name = args.backend or (
        config.backend if config.backend != "auto" else voice.backend
    )
    backend_root = (
        Path(args.backend_root)
        if args.backend_root
        else workspace.backend_root(config, name)
    )
    dataset = (
        Path(args.dataset)
        if args.dataset
        else workspace.work / "training" / voice_id / "dataset"
    )
    backend = create(
        name,
        engine_root=workspace.root,
        model_root=backend_root,
        device=config.device,
        python=args.python or config.backend_python or None,
    )
    fit = getattr(backend, "fit", None)
    prepare = getattr(backend, "prepare", None)
    if not callable(fit):
        raise WorkspaceError(f"adapter {name!r} does not support training")
    version = args.weights_version or config.version
    try:
        if args.dry_run:
            result = fit(
                workspace,
                voice_id,
                epochs_s2=args.epochs_s2,
                epochs_s1=args.epochs_s1,
                batch=args.batch,
                version=version,
                lora_rank=args.lora_rank,
                dry_run=True,
            )
            print(f"s2      {result.s2_config}")
            print(f"s1      {result.s1_config}")
            print("dry run: no preprocessing or training was started")
            return 0

        if args.plan:
            built = build_dataset(workspace, args.plan, output=dataset, force=args.force)
            print(f"dataset {built.root}  {built.count} clips / {built.seconds:.1f}s")
        if callable(prepare):
            prepared = prepare(
                workspace,
                dataset=dataset,
                experiment=voice_id,
                version=version,
            )
            print(f"prepared {prepared.opt_dir}")
        result = fit(
            workspace,
            voice_id,
            epochs_s2=args.epochs_s2,
            epochs_s1=args.epochs_s1,
            batch=args.batch,
            version=version,
            lora_rank=args.lora_rank,
        )
        print(f"weights  {result.gpt}  {result.sovits}")
        return 0
    finally:
        close = getattr(backend, "close", None)
        if callable(close):
            close()


def _cmd_doctor(args) -> int:
    report = doctor_check(args.engine)
    if args.json:
        _json(report)
    else:
        print(f"dafiyu {report['version']} (protocol {report['protocol']})")
        for item in report["checks"]:
            mark = "ok  " if item["ok"] else "FAIL"
            print(f"[{mark}] {item['name']:18} {item['detail']}")
        if not report["ok"]:
            print("\nhints:")
            for hint in report["hints"]:
                print(f"  - {hint}")
    return 0 if report["ok"] else 1


def _cmd_export(args) -> int:
    workspace = Workspace(args.engine).ensure()
    target = export_voice(workspace, args.voice, args.out)
    print(f"voice    {args.voice}")
    print(f"release  {target}")
    print("copy it under another engine's voices/ directory; it is selectable immediately")
    return 0


# ---------------------------------------------------------------------- output


def _print_result(reply: dict, as_json: bool) -> None:
    if as_json:
        _json(reply)
        return
    print(f"spoke   {reply.get('dur', '?')}s")
    print(f"file    {reply.get('path')}")
    if reply.get("parts"):
        print(f"parts   {reply['parts']}")
    if not reply.get("play", True):
        print("play    off")


def _print_status(reply: dict) -> None:
    config = reply.get("config") or {}
    backend = reply.get("backend") or {}
    voice = reply.get("voice") or {}
    print(f"engine   {reply.get('version')}  protocol {reply.get('protocol')}  pid {reply.get('pid')}")
    print(f"root     {reply.get('root')}")
    print(f"listen   {'yes' if reply.get('listening', True) else 'no'}  port {config.get('port')}")
    print(f"backend  {backend.get('name')}  {backend.get('root')}  {backend.get('device')}")
    if backend.get("missing"):
        print(f"missing  {'; '.join(backend['missing'])}")
    if voice:
        print(f"voice    {voice.get('id')} ({voice.get('name')})  {','.join(voice.get('languages') or [])}")
    else:
        print(f"voice    none  {reply.get('voice_error') or ''}".rstrip())
    print(
        "config   "
        f"backend={config.get('backend')} model={config.get('model')} "
        f"volume={config.get('volume')} part={config.get('part_min')}-{config.get('part_max')}"
    )
    if reply.get("voice_errors"):
        for error in reply["voice_errors"]:
            print(f"! {error}", file=sys.stderr)


def _json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
