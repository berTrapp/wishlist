"""Gera os modelos 3D dos desejos a partir da foto do produto.

Roda no GitHub Actions (.github/workflows/modelos-3d.yml). Dois modos:

  python worker.py queue
      Lê a fila no Supabase, gera cada modelo no TRELLIS (Hugging Face), otimiza o .glb,
      guarda no bucket "models" e marca o desejo como pronto.
      Precisa de SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY. HF_TOKEN usa a cota grátis da sua conta.

  python worker.py demo <demo.json> <pasta dos modelos> <pasta das fotos>
      Gera os modelos dos produtos de exemplo (a demonstração do portfólio) a partir de fotos
      livres do Wikimedia Commons. Itens com "image" no demo.json são gerados (e pulados se o
      modelo já existe); itens só com "queries" juntam fotos candidatas para alguém escolher.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from gradio_client import Client, handle_file

SPACE = os.environ.get("MODEL_SPACE", "trellis-community/TRELLIS")
HF_TOKEN = os.environ.get("HF_TOKEN") or None
MAX_PER_RUN = int(os.environ.get("MAX_PER_RUN", "3"))
DAILY_PER_USER = int(os.environ.get("DAILY_PER_USER", "3"))
MAX_ATTEMPTS = 2
UA = "WishListModelWorker/1.0 (https://github.com/berTrapp/wishlist)"


class QuotaError(Exception):
    """A cota grátis de GPU do Hugging Face acabou por hoje (ou o Space está cheio)."""


def log(*a: object) -> None:
    print(*a, flush=True)


# ---------------------------------------------------------------- geração


def download(url: str, dest: Path) -> Path:
    r = requests.get(url, headers={"User-Agent": UA, "Accept": "image/*"}, timeout=60)
    r.raise_for_status()
    if not r.headers.get("content-type", "").startswith("image/"):
        raise RuntimeError(f"a foto não é uma imagem ({r.headers.get('content-type')})")
    dest.write_bytes(r.content)
    return dest


def pick_file(value: object) -> str | None:
    """As respostas do Gradio vêm como caminho, dict com 'value'/'path' ou lista."""
    if isinstance(value, str) and value.lower().endswith(".glb"):
        return value
    if isinstance(value, dict):
        for k in ("value", "path", "name"):
            found = pick_file(value.get(k))
            if found:
                return found
    if isinstance(value, (list, tuple)):
        for v in value:
            found = pick_file(v)
            if found:
                return found
    return None


def generate_glb(image: Path) -> Path:
    try:
        client = Client(SPACE, hf_token=HF_TOKEN, verbose=False)
        try:
            client.predict(api_name="/start_session")
        except Exception as e:  # noqa: BLE001 - alguns Spaces já criam a sessão sozinhos
            log("  start_session:", e)
        clean = client.predict(image=handle_file(str(image)), api_name="/preprocess_image")
        result = client.predict(
            image=handle_file(clean),
            multiimages=[],
            seed=0,
            ss_guidance_strength=7.5,
            ss_sampling_steps=12,
            slat_guidance_strength=3.0,
            slat_sampling_steps=12,
            multiimage_algo="stochastic",
            mesh_simplify=0.95,
            texture_size=1024,
            api_name="/generate_and_extract_glb",
        )
    except Exception as e:  # noqa: BLE001
        text = str(e)
        if any(w in text.lower() for w in ("quota", "zerogpu", "too many requests", "429")):
            raise QuotaError(text) from e
        raise
    glb = pick_file(result)
    if not glb or not Path(glb).exists():
        raise RuntimeError(f"o Space não devolveu um .glb: {result!r}"[:500])
    return Path(glb)


def optimize(src: Path, dest: Path) -> Path:
    """Comprime malha (meshopt) e textura (webp): de ~10 MB para algumas centenas de KB."""
    cmd = [
        "npx", "--yes", "@gltf-transform/cli@4.5.1", "optimize", str(src), str(dest),
        "--compress", "meshopt", "--texture-compress", "webp", "--texture-size", "1024",
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300)
        return dest
    except Exception as e:  # noqa: BLE001 - sem otimizar, o arquivo original ainda serve
        log("  otimização falhou, usando o .glb original:", getattr(e, "stderr", e))
        shutil.copy(src, dest)
        return dest


def image_to_model(image_url: str, work: Path) -> Path:
    ext = ".png" if ".png" in image_url.lower() else ".jpg"
    photo = download(image_url, work / f"foto{ext}")
    raw = generate_glb(photo)
    return optimize(raw, work / "modelo.glb")


# ---------------------------------------------------------------- fila do app


class Supabase:
    def __init__(self) -> None:
        self.url = os.environ["SUPABASE_URL"].rstrip("/")
        key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        self.h = {"apikey": key, "Authorization": f"Bearer {key}"}

    def rest(self, method: str, path: str, body: object = None, prefer: str | None = None):
        h = dict(self.h)
        if prefer:
            h["Prefer"] = prefer
        r = requests.request(method, f"{self.url}/rest/v1/{path}", headers=h, json=body, timeout=30)
        r.raise_for_status()
        return r.json() if r.content else None

    def update_wish(self, wish_id: str, **fields: object) -> None:
        fields["model_updated_at"] = datetime.now(timezone.utc).isoformat()
        self.rest("PATCH", f"wishes?id=eq.{wish_id}", fields)

    def upload(self, path: str, file: Path) -> str:
        r = requests.post(
            f"{self.url}/storage/v1/object/models/{path}",
            headers={**self.h, "Content-Type": "model/gltf-binary", "x-upsert": "true", "cache-control": "31536000"},
            data=file.read_bytes(),
            timeout=120,
        )
        r.raise_for_status()
        return f"{self.url}/storage/v1/object/public/models/{path}"


def run_queue() -> int:
    if not os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
        log("Segredos do Supabase não configurados no GitHub; nada a fazer.")
        return 0
    sb = Supabase()
    # Só um trabalho roda por vez (concurrency no workflow), então "generating" aqui é de uma execução que caiu
    queue = sb.rest(
        "GET",
        "wishes?select=id,user_id,image_url,model_attempts"
        "&model_status=in.(queued,generating)&image_url=not.is.null&status=eq.active"
        "&order=created_at&limit=50",
    )
    log(f"{len(queue)} modelo(s) na fila")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used: dict[str, int] = {}
    done = 0
    for w in queue:
        if done >= MAX_PER_RUN:
            log("Limite desta execução atingido; o resto fica para a próxima.")
            break
        uid = w["user_id"]
        if uid not in used:
            runs = sb.rest("GET", f"model_runs?select=id&user_id=eq.{uid}&created_at=gte.{today}")
            used[uid] = len(runs)
        if used[uid] >= DAILY_PER_USER:
            log(f"{w['id']}: limite diário da conta atingido, fica para amanhã")
            continue

        log(f"{w['id']}: gerando")
        sb.update_wish(w["id"], model_status="generating")
        with tempfile.TemporaryDirectory() as tmp:
            try:
                glb = image_to_model(w["image_url"], Path(tmp))
                url = sb.upload(f"{uid}/{w['id']}-{int(time.time())}.glb", glb)
                sb.update_wish(w["id"], model_status="ready", model_url=url, model_error=None)
                sb.rest("POST", "model_runs", {"user_id": uid, "wish_id": w["id"], "ok": True}, prefer="return=minimal")
                log(f"{w['id']}: pronto ({glb.stat().st_size // 1024} KB)")
            except QuotaError as e:
                # Não conta como tentativa: volta para a fila e para tudo até a cota renovar
                sb.update_wish(w["id"], model_status="queued")
                log("Cota de GPU do Hugging Face esgotada; a fila continua na próxima execução.", str(e)[:300])
                break
            except Exception as e:  # noqa: BLE001
                attempts = w["model_attempts"] + 1
                status = "failed" if attempts >= MAX_ATTEMPTS else "queued"
                sb.update_wish(w["id"], model_status=status, model_attempts=attempts, model_error=str(e)[:500])
                sb.rest("POST", "model_runs", {"user_id": uid, "wish_id": w["id"], "ok": False, "error": str(e)[:500]}, prefer="return=minimal")
                log(f"{w['id']}: falhou ({attempts}/{MAX_ATTEMPTS}):", str(e)[:500])
        used[uid] += 1
        done += 1
    return 0


# ---------------------------------------------------------------- demonstração

FREE_LICENSES = ("cc0", "public domain", "pd", "cc by ", "cc by-sa ", "cc-by", "cc-by-sa")


def commons_search(query: str, limit: int = 8) -> list[dict]:
    """Fotos com licença livre do Wikimedia Commons para a busca."""
    r = requests.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
            "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": 15,
            "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1024,
        },
        headers={"User-Agent": UA},
        timeout=30,
    )
    r.raise_for_status()
    pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    found = []
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if info.get("mime") not in ("image/jpeg", "image/png") or not lic.lower().startswith(FREE_LICENSES):
            continue
        found.append({
            "file": p["title"],
            "page": info.get("descriptionurl"),
            "image": info.get("thumburl") or info.get("url"),
            "license": lic,
            "author": meta.get("Artist", {}).get("value", ""),
        })
    return found[:limit]


def run_demo(spec_path: str, out_dir: str, photos_dir: str) -> int:
    spec = json.loads(Path(spec_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    photos = Path(photos_dir)
    photos.mkdir(parents=True, exist_ok=True)
    credits_file = out / "credits.json"
    credits = json.loads(credits_file.read_text()) if credits_file.exists() else []
    failed = 0
    for item in spec:
        wid = item["id"]
        if (out / f"{wid}.glb").exists():
            log(f"{wid}: já existe, pulando")
            continue
        if not item.get("image"):
            # Sem foto escolhida: só junta candidatas para alguém escolher (não gasta GPU)
            cand = photos / "candidatas"
            cand.mkdir(exist_ok=True)
            options = []
            for q in item.get("queries", []):
                try:
                    options += commons_search(q)
                except Exception as e:  # noqa: BLE001
                    log(f"  busca '{q}' falhou:", e)
            for i, o in enumerate(options):
                try:
                    download(o["image"], cand / f"{wid}-{i:02d}.jpg")
                except Exception as e:  # noqa: BLE001
                    log(f"  {o['file']}: {e}")
            (cand / f"{wid}.json").write_text(json.dumps(options, ensure_ascii=False, indent=2))
            log(f"{wid}: {len(options)} foto(s) candidata(s)")
            continue
        log(f"{wid}: gerando a partir da foto escolhida")
        try:
            photo = {"image": item["image"], **item.get("credit", {})}
            log(f"  {photo.get('file', photo['image'])} ({photo.get('license', '?')})")
            with tempfile.TemporaryDirectory() as tmp:
                glb = image_to_model(photo["image"], Path(tmp))
                shutil.copy(glb, out / f"{wid}.glb")
                for f in Path(tmp).glob("foto.*"):
                    shutil.copy(f, photos / f"{wid}{f.suffix}")
            credits = [c for c in credits if c.get("id") != wid] + [{"id": wid, **photo}]
            log(f"{wid}: pronto ({(out / f'{wid}.glb').stat().st_size // 1024} KB)")
        except QuotaError as e:
            log("Cota de GPU do Hugging Face esgotada; o resto fica para a próxima execução.", str(e)[:300])
            break
        except Exception as e:  # noqa: BLE001
            failed += 1
            log(f"{wid}: falhou:", str(e)[:500])
    credits_file.write_text(json.dumps(credits, ensure_ascii=False, indent=2))
    return 1 if failed and failed == len(spec) else 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "queue"
    if mode == "demo":
        sys.exit(run_demo(sys.argv[2], sys.argv[3], sys.argv[4]))
    sys.exit(run_queue())
