"""Publish one frozen progress snapshot in the trusted source checkout."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from compact_tape import read_cursor_record


START = "<!-- sat-search-status:start -->"
END = "<!-- sat-search-status:end -->"
SHA = r"[0-9a-f]{40}"
FINGERPRINT = r"[0-9a-f]{64}"


def read_state(path):
    if path.is_symlink():
        raise ValueError(f"Se esperaba un archivo de datos: {path}")
    if not path.exists():
        return None
    data = (read_cursor_record(path, metadata_only=True) if path.name == "cursor.json"
            else json.loads(path.read_text(encoding="utf-8")))
    if not isinstance(data, dict):
        raise ValueError(f"Estado JSON incorrecto: {path}")
    return data


def natural(obj, field, minimum=0):
    value = obj.get(field)
    if type(value) is not int or value < minimum:
        raise ValueError(f"Se esperaba un número natural en {field}")
    return value


def replay(bits, fuel):
    if not isinstance(bits, str) or not re.fullmatch(r"[01]+", bits):
        raise ValueError("El candidato debe contener una cadena de bits")
    subprocess.run(["lake", "build", "checkcert"], check=True)
    result = subprocess.run(
        ["lake", "env", ".lake/build/bin/checkcert", str(fuel)],
        input=bits + "\n", text=True, capture_output=True,
    )
    if result.returncode:
        raise ValueError(f"Lean no aceptó el candidato (código {result.returncode})")
    match = re.fullmatch(r"machine = (.+)\nconstant = (0|[1-9][0-9]*)\n",
                         result.stdout, flags=re.DOTALL)
    if not match:
        raise ValueError("El verificador no devolvió la máquina y la constante")
    return match.group(1), int(match.group(2)), result.stdout


def archive(found, args, stamp):
    if not args.checkpoint_commit:
        raise ValueError("El certificado requiere una instantánea de origen")
    if natural(found, "schema") != 1:
        raise ValueError("Formato de certificado desconocido")
    phase = natural(found, "phase", 1)
    index = natural(found, "index")
    fuel = natural(found, "checker_fuel", 1)
    machine, constant, decoded = replay(found.get("bits"), fuel)
    path = Path("resultados") / args.fingerprint / "found.json"
    record = {
        "schema": 1, "phase": phase, "index": index, "checker_fuel": fuel,
        "bits": found["bits"], "machine": machine, "constant": constant, "decoded": decoded,
        "fingerprint": args.fingerprint, "checkpoint_commit": args.checkpoint_commit,
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "checkpoint_time": stamp,
    }
    previous = read_state(path)
    if previous is not None:
        # Later checkpoints can refer to the same discovery. Keep its first provenance.
        for field in ("fingerprint", "bits", "machine", "constant"):
            if previous.get(field) != record[field]:
                raise ValueError(f"Conflicto con el certificado archivado en {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)
    return path


def render_section(args, stamp, cursor, explore, verified):
    lines = [START, "## Estado de la búsqueda", ""]
    repo = f"https://github.com/{args.repository}"
    if verified:
        immutable = f"{repo}/blob/{args.checkpoint_commit}/runs/{args.fingerprint}/found.json"
        lines += [
            "**Lean 4 verificó una máquina que decide SAT en tiempo lineal.**",
            f"[Máquina, constante y prueba]({verified.as_posix()}) · "
            f"[Datos originales del hallazgo]({immutable})", "",
        ]
    elif cursor is not None or explore is not None:
        lines += ["Hasta esta instantánea, la búsqueda de esta versión sigue sin certificado.", ""]
    else:
        lines += ["Pendiente del primer punto de guardado de esta versión.", ""]
    if cursor is not None:
        phase = natural(cursor, "phase", 1)
        index = natural(cursor, "index")
        lines += [f"- Búsqueda de Levin en la fase **{phase}**, índice **{index}**."]
    if explore is not None:
        ordinal = explore.get("next")
        if not isinstance(ordinal, str) or not re.fullmatch(r"0|[1-9][0-9]*", ordinal):
            raise ValueError("Ordinal de exploración incorrecto")
        lines += [f"- El explorador de máquinas multicinta seguirá en el índice **{ordinal}**."]
    if args.checkpoint_commit and (cursor is not None or explore is not None or verified):
        url = f"{repo}/tree/{args.checkpoint_commit}/runs/{args.fingerprint}"
        lines += [f"- Último punto de guardado el {stamp}. [Abrir la instantánea]({url})"]
    previous = sorted(p for p in Path("resultados").glob("*/found.json")
                      if re.fullmatch(FINGERPRINT, p.parent.name) and p != verified)
    if previous:
        lines += ["", "### Certificados archivados", ""]
        lines += [f"- [Versión `{p.parent.name}`]({p.as_posix()})" for p in previous]
    return "\n".join(lines + ["", END])


def update_readme(section):
    path = Path("README.md")
    original = path.read_text(encoding="utf-8")
    if START in original or END in original:
        if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
            raise ValueError("Delimitadores de estado incorrectos en README.md")
        before = original[:original.index(START)]
        after = original[original.index(END) + len(END):]
        updated = before + section + after
    else:
        heading, separator, rest = original.partition("\n")
        if not heading.startswith("# ") or not separator:
            raise ValueError("README.md necesita un título o delimitadores de estado")
        updated = heading + "\n\n" + section + "\n" + rest
    if updated != original:
        path.write_text(updated, encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--fingerprint", required=True)
    parser.add_argument("--checkpoint-commit")
    parser.add_argument("--timestamp")
    parser.add_argument("--archive-only", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", args.repository):
        parser.error("nombre de repositorio incorrecto")
    if not re.fullmatch(FINGERPRINT, args.fingerprint):
        parser.error("huella incorrecta")
    stamp = None
    if args.checkpoint_commit:
        if not re.fullmatch(SHA, args.checkpoint_commit) or not args.timestamp:
            parser.error("se requieren un SHA completo y la fecha del punto de guardado")
        dt = datetime.fromisoformat(args.timestamp.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            parser.error("falta la zona horaria del punto de guardado")
        stamp = dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    found = read_state(args.state_dir / "found.json")
    verified = archive(found, args, stamp) if found is not None else None
    if args.archive_only:
        if verified is None:
            raise ValueError("No se encontró un certificado para archivar")
        return
    cursor = read_state(args.state_dir / "cursor.json")
    explore = read_state(args.state_dir / "explore.json")
    if (cursor is not None or explore is not None) and not args.checkpoint_commit:
        raise ValueError("Los cursores requieren una instantánea de origen")
    update_readme(render_section(args, stamp, cursor, explore, verified))


if __name__ == "__main__":
    if hasattr(sys, "set_int_max_str_digits"):
        sys.set_int_max_str_digits(0)
    main()
