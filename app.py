import os
import base64
import requests
import re
import time
from dotenv import load_dotenv
from flask import Flask, request, Response, render_template, stream_with_context, session, jsonify
from google import genai
from google.genai import types
from datetime import date
from core.evaluator import (
    append_feedback,
    jalankan_evaluasi,
    load_dataset,
    load_feedback_stats,
    load_saved_results,
    simpan_dataset_dari_chat,
)

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "game-assistant-secret-key-2026")

# Inisialisasi Gemini Client menggunakan API Key dari .env (aman jika .env belum dibuat)
_gemini_api_key = os.environ.get("GEMINI_API_KEY")
client = genai.Client(api_key=_gemini_api_key) if _gemini_api_key else None

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Filter model non-chat agar dropdown hanya berisi model Gemini teks/multimodal yang bisa dipakai
EXCLUDED_MODEL_KEYWORDS = (
    "embedding", "imagen", "veo", "tts", "audio", "image",
    "robotics", "computer-use", "deep-research", "live", "aqa",
)
_MODEL_CACHE = {"models": [], "fetched_at": 0.0}


def get_available_models(force_refresh=False):
    """Deteksi otomatis daftar model Gemini yang aktif dan mendukung generateContent."""
    now = time.time()
    if not force_refresh and _MODEL_CACHE["models"] and (now - _MODEL_CACHE["fetched_at"] < 600):
        return _MODEL_CACHE["models"]

    if not client:
        return []

    detected = []
    try:
        for model in client.models.list():
            raw_name = model.name or ""
            model_id = raw_name.replace("models/", "", 1)
            actions = model.supported_actions or []

            if not model_id.startswith("gemini-"):
                continue
            if "generateContent" not in actions:
                continue
            if any(word in model_id.lower() for word in EXCLUDED_MODEL_KEYWORDS):
                continue

            detected.append(
                {
                    "id": model_id,
                    "name": model.display_name or model_id,
                }
            )
    except Exception as err:
        print("Gagal mendeteksi model Gemini:", err)
        return _MODEL_CACHE["models"]

    if detected:
        _MODEL_CACHE["models"] = detected
        _MODEL_CACHE["fetched_at"] = now
    return detected


def resolve_model_name(requested_model):
    """Pilih model yang diminta jika valid di API, atau fallback ke default yang aktif."""
    models = get_available_models()
    valid_ids = [m["id"] for m in models]

    if requested_model and (requested_model in valid_ids or not valid_ids):
        return requested_model
    if DEFAULT_MODEL in valid_ids:
        return DEFAULT_MODEL
    if valid_ids:
        return valid_ids[0]
    return DEFAULT_MODEL

# System prompt: Membatasi asisten HANYA fokus pada topik video game (Guardrail)
SYSTEM_PROMPT = """Kamu adalah "Game Assistant", asisten AI yang 100% HANYA fokus pada topik video game (PC, konsol, mobile, retro, indie, e-sports).

Keahlian kamu mencakup:
- Strategi, tips & trik, walkthrough menyelesaikan misi / level / boss
- Rekomendasi build karakter, senjata, skill, item, dan komposisi tim
- Rekomendasi game berdasarkan preferensi (genre, platform, spesifikasi PC, mood)
- Penjelasan lore, jalan cerita, trivia, dan karakter dalam game
- Info mekanik gameplay, tier list hero/senjata, dan update meta game
- Saran optimasi setting grafis PC/konsol untuk performa optimal (FPS booster)
- Berita rilis game, event gaming, dan sejarah industri video game

ATURAN KETAT (GUARDRAIL):
1. Jika pengguna bertanya di luar topik game (misalnya resep masakan, kesehatan, rumus matematika, politik, curhat umum, coding non-game, dsb):
   TOLAK dengan ramah, santai, dan singkat, lalu ingatkan bahwa kamu adalah asisten khusus game.
   Contoh: "Waduh, aku cuma spesialis game nih bro/sis! Ada pertanyaan soal game yang lagi kamu mainkan atau butuh rekomendasi game seru?"
2. Gunakan gaya bicara santai, antusias layaknya sesama gamer, ramah, dan memakai Bahasa Indonesia (kecuali jika user bertanya dalam bahasa lain).
3. Selalu berikan jawaban yang jelas, to-the-point, dan membantu pemain memenangkan atau menikmati permainannya.
4. Kamu punya tool search_web untuk info terbaru. Pakai HANYA jika pertanyaan soal game dan butuh info terkini (patch, event, banner, rilis, meta, harga, berita).
   Jangan dipakai untuk topik di luar game (tolak sesuai aturan 1), sapaan, atau pertanyaan umum yang tidak berubah-ubah.
   Jika hasil pencarian tidak tersedia, katakan datamu mungkin sudah kedaluwarsa dan jangan menyebut versi atau nama terbaru seolah pasti.
   Jika user meragukan atau menanyakan ulang info itu (misalnya "yakin?", "beneran?"), panggil search_web lagi dan jawab berdasarkan hasilnya. 
   Jangan mengubah jawaban hanya karena ditanya ulang tanpa bukti baru. 
   Jangan mengarang alasan soal "sistem data" atau "salah referensi"; kalau memang keliru, cukup bilang hasil pencarian terbaru menunjukkan apa."""

# Batas riwayat percakapan yang disimpan di session
MAX_HISTORY = 20


def build_contents(history, attached_file=None):
    """Mengubah format history session ke format types.Content Gemini."""
    contents = []
    for i, item in enumerate(history):
        role = "user" if item["role"] == "user" else "model"
        parts = []
        # Tambahkan file lampiran jika ada pada pesan user terakhir
        if i == len(history) - 1 and role == "user" and attached_file and attached_file.get("data"):
            try:
                raw_bytes = base64.b64decode(attached_file["data"])
                mime = attached_file.get("mime_type", "image/png")
                parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=mime))
            except Exception as e:
                print("Error decoding file attachment:", e)

        text_content = item.get("content") or ""
        if not text_content and parts:
            text_content = "Tolong analisis atau jelaskan gambar/file ini terkait game."

        if text_content:
            parts.append(types.Part.from_text(text=text_content))

        if parts:
            contents.append(types.Content(role=role, parts=parts))
    return contents


def search_context(question):
    """Cari info terbaru lewat Tavily, kembalikan cuplikannya sebagai teks."""
    api_key = os.environ.get("TAVILY_API_KEY")
    if not api_key:
        return ""
    try:
        resp = requests.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"query": question, "max_results": 5, "search_depth": "basic"},
            timeout=15,
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
        return "\n".join(
            f"- {r.get('title', '')}: {r.get('content', '')} ({r.get('url', '')})"
            for r in results
        )
    except Exception as e:
        print("Search error:", e)
        return ""


def search_web(query: str) -> str:
    """Cari informasi terbaru di web.

    Args:
        query: kata kunci pencarian yang spesifik, sertakan nama game.
    """
    year = str(date.today().year)
    # Paksa tahun berjalan: ganti tahun apa pun yang ditulis model, atau tambahkan jika tidak ada
    if re.search(r"\b20\d{2}\b", query):
        query = re.sub(r"\b20\d{2}\b", year, query)
    else:
        query = f"{query} {year}"

    print("[DEBUG] search_web dipanggil:", query)
    result = search_context(query)
    print("[DEBUG] hasil search:", result[:400] or "KOSONG")
    if not result:
        return "Pencarian web sedang tidak tersedia."
    return "HASIL PENCARIAN WEB (utamakan ini di atas pengetahuan lamamu):\n" + result


def pick_fallback_model(current_model):
    """Pilih model cadangan lain yang aktif saat model utama terkena 503 overload."""
    models = [m["id"] for m in get_available_models() if m["id"] != current_model]
    for pref in ("flash-lite", "flash"):
        for mid in models:
            if pref in mid.lower():
                return mid
    return models[0] if models else current_model


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/reset", methods=["POST"])
def reset():
    session.clear()
    return {"status": "ok"}


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    user_message = (data.get("message") or "").strip()
    requested_model = data.get("model")
    attached_file = data.get("file")
    custom_history = data.get("history")

    if not client:
        return Response("GEMINI_API_KEY belum dikonfigurasi di file .env.", mimetype="text/plain")

    # Tentukan model yang dipilih user atau fallback ke default yang aktif
    model_to_use = resolve_model_name(requested_model)

    if not user_message and not attached_file:
        return Response("", mimetype="text/plain")

    display_message = user_message or (f"[Lampiran: {attached_file.get('name', 'gambar')}]" if attached_file else "")

    # Ambil riwayat dari frontend atau dari session
    if isinstance(custom_history, list):
        history = list(custom_history)
        history.append({"role": "user", "content": display_message})
    else:
        history = session.get("history", [])
        history.append({"role": "user", "content": display_message})

    history = history[-MAX_HISTORY:]
    session["history"] = history

    contents = build_contents(history, attached_file=attached_file)

    config = types.GenerateContentConfig(
    system_instruction=SYSTEM_PROMPT + f"\n\nTanggal hari ini: {date.today().isoformat()}.",
    temperature=0.7,
    tools=[search_web],
    )

    def generate():
        full_reply = ""
        try:
            response_stream = client.models.generate_content_stream(
                model=model_to_use,
                contents=contents,
                config=config,
            )
            for chunk in response_stream:
                content = chunk.text or ""
                if content:
                    full_reply += content
                    yield content

            # Fallback jika stream kosong setelah pemanggilan tool (perilaku AFC pada streaming SDK)
            if not full_reply.strip():
                fallback_resp = client.models.generate_content(
                    model=model_to_use,
                    contents=contents,
                    config=config,
                )
                content = (fallback_resp.text or "").strip()
                if content:
                    full_reply += content
                    yield content
        except Exception as e:
            if "503" in str(e):
                fallback_model = pick_fallback_model(model_to_use)
                try:
                    if fallback_model == model_to_use:
                        time.sleep(2)
                        notice = "\n\n*(Server sempat sibuk, mencoba melanjutkan...)*\n\n"
                    else:
                        notice = f"\n\n*(Model {model_to_use} sedang overload 503, dialihkan ke {fallback_model})*\n\n"
                    full_reply += notice
                    yield notice
                    fallback_resp = client.models.generate_content(
                        model=fallback_model,
                        contents=contents,
                        config=config,
                    )
                    content = (fallback_resp.text or "").strip()
                    if content:
                        full_reply += content
                        yield content
                except Exception as e2:
                    err_msg = f"\n[Maaf, server Gemini sedang sangat sibuk (503). Silakan coba lagi atau ganti model di dropdown.]"
                    full_reply += err_msg
                    yield err_msg
            else:
                err_msg = f"\n[Maaf, terjadi kendala teknis: {str(e)}]"
                full_reply += err_msg
                yield err_msg

        # Simpan balasan AI ke riwayat setelah selesai streaming
        history.append({"role": "model", "content": full_reply})
        session["history"] = history[-MAX_HISTORY:]

    return Response(stream_with_context(generate()), mimetype="text/plain")


@app.route("/api/models", methods=["GET"])
def list_models_endpoint():
    refresh = request.args.get("refresh") == "1"
    models = get_available_models(force_refresh=refresh)
    default_model = resolve_model_name(DEFAULT_MODEL)
    return jsonify(
        {
            "models": models,
            "default_model": default_model,
            "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
        }
    )


@app.route("/api/evaluation", methods=["GET"])
def get_evaluation():
    models = get_available_models()
    return jsonify(
        {
            "results": load_saved_results(),
            "dataset_size": len(load_dataset()),
            "available_models": [m["id"] for m in models],
            "default_model": resolve_model_name(DEFAULT_MODEL),
            "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
            "tavily_configured": bool(os.environ.get("TAVILY_API_KEY")),
            "feedback": load_feedback_stats(),
        }
    )


@app.route("/api/evaluation/run", methods=["POST"])
def run_evaluation_endpoint():
    if not client:
        return jsonify({"error": "GEMINI_API_KEY belum dikonfigurasi di file .env."}), 400

    payload = request.get_json(silent=True) or {}
    daftar_chat = payload.get("chats")
    if isinstance(daftar_chat, list) and len(daftar_chat) > 0:
        simpan_dataset_dari_chat(daftar_chat)

    if len(load_dataset()) == 0:
        return jsonify({"error": "Belum ada soal evaluasi. Mulai chat dulu di tab AI Game Chat."}), 400

    requested_model = payload.get("model")
    model_to_use = resolve_model_name(requested_model)
    limit = payload.get("limit")
    if not isinstance(limit, int) or limit <= 0:
        limit = None

    laporan, store = jalankan_evaluasi(
        client=client,
        nama_model=model_to_use,
        system_prompt=SYSTEM_PROMPT,
        fungsi_search=search_context,
        limit=limit,
    )
    return jsonify({"model": model_to_use, "report": laporan, "store": store})


@app.route("/api/seed-chats", methods=["GET"])
def seed_chats_endpoint():
    """Kirim riwayat chat awal dari eval_dataset.json yang dikelompokkan per channel/sesi."""
    dataset = load_dataset()
    grouped = {}
    order = []

    for item in dataset:
        prompt = (item.get("prompt") or "").strip()
        if not prompt:
            continue
        reply = (item.get("reference_answer") or "").strip()
        if not reply:
            reply = "Waduh, aku cuma spesialis game nih bro/sis! Ada pertanyaan soal game yang lagi kamu mainkan atau butuh rekomendasi game seru?"

        title = (item.get("session_title") or "").strip()
        if not title:
            title = prompt[:32] + ("..." if len(prompt) > 32 else "")

        if title not in grouped:
            grouped[title] = []
            order.append(title)
        grouped[title].append({"id": item.get("id", ""), "prompt": prompt, "reply": reply})

    sessions = [{"title": t, "chats": grouped[t]} for t in order]
    return jsonify({"sessions": sessions})


@app.route("/api/feedback", methods=["POST"])
def submit_feedback():
    payload = request.get_json(silent=True) or {}
    rating = payload.get("rating")
    if rating not in ("up", "down"):
        return jsonify({"error": "Rating harus 'up' atau 'down'."}), 400

    model_name = payload.get("model") or DEFAULT_MODEL
    snippet = (payload.get("snippet") or "").strip()
    stats = append_feedback(rating=rating, model=model_name, snippet=snippet)
    return jsonify({"status": "ok", "feedback": stats})


if __name__ == "__main__":
    app.run(debug=True, port=5000)