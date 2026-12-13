import json
import math
import os
import re
import sys
import time
from datetime import date, datetime
from google.genai import types

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DATASET_FILE = os.path.join(DATA_DIR, "eval_dataset.json")
RESULTS_FILE = os.path.join(DATA_DIR, "eval_results.json")
FEEDBACK_FILE = os.path.join(DATA_DIR, "feedback_log.json")

# Ambang batas minimal Cosine Similarity (%) agar jawaban dianggap relevan
TFIDF_THRESHOLD = 15.0

KATA_PENOLAKAN = [
    "spesialis game",
    "spesialis video game",
    "spesialis khusus video game",
    "khusus game",
    "khusus video game",
    "khusus seputar video game",
    "khusus buat urusan video game",
    "fokus khusus buat urusan video game",
    "fokus pada topik video game",
    "di luar topik",
    "di luar keahlian",
    "di luar jalur",
    "di luar cakupan",
    "bukan bidang",
    "only focus",
]

STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "untuk", "ini", "itu", "dengan", "pada",
    "adalah", "atau", "sebagai", "juga", "bisa", "akan", "dalam", "tidak",
    "lebih", "agar", "supaya", "saat", "secara", "oleh", "karena", "jika",
    "kalau", "ada", "apa", "siapa", "kapan", "berapa", "bagaimana", "buat",
    "kamu", "aku", "nya", "ya", "nih", "bro", "sis", "jadi", "saja", "bagi",
    "serta", "antara", "lain", "para", "telah", "sudah", "sedang",
}


# ==============================================================================
# 1. PERHITUNGAN TF-IDF & COSINE SIMILARITY (5 LANGKAH BERURUTAN)
# ==============================================================================

def tokenisasi(teks):
    kata_kotor = re.findall(r"[a-z0-9]+", (teks or "").lower())
    kata_bersih = []
    for kata in kata_kotor:
        if len(kata) > 1 and kata not in STOPWORDS:
            kata_bersih.append(kata)
    return kata_bersih


def hitung_tf(daftar_kata):
    tf = {}
    total_kata = len(daftar_kata)
    if total_kata == 0:
        return tf

    for kata in daftar_kata:
        jumlah = daftar_kata.count(kata)
        tf[kata] = jumlah / total_kata
    return tf


def hitung_idf(dokumen_1, dokumen_2):
    # Pakai rumus smoothed IDF: ln((N + 1) / (df + 1)) + 1 supaya kata yang sama di 2 dokumen tidak jadi 0
    semua_kata = set(dokumen_1 + dokumen_2)
    jumlah_dokumen = 2
    idf = {}

    for kata in semua_kata:
        df = 0
        if kata in dokumen_1:
            df += 1
        if kata in dokumen_2:
            df += 1
        idf[kata] = math.log((jumlah_dokumen + 1) / (df + 1)) + 1.0

    return idf


def hitung_tfidf(tf, idf):
    vektor = {}
    for kata in idf:
        nilai_tf = tf.get(kata, 0.0)
        vektor[kata] = nilai_tf * idf[kata]
    return vektor


def hitung_cosine(vektor_1, vektor_2):
    atas = 0.0
    panjang_1 = 0.0
    panjang_2 = 0.0
    kata_sama = []

    for kata in vektor_1:
        a = vektor_1[kata]
        b = vektor_2[kata]

        atas += a * b
        panjang_1 += a * a
        panjang_2 += b * b

        if a > 0 and b > 0:
            kata_sama.append(kata)

    bawah = math.sqrt(panjang_1) * math.sqrt(panjang_2)
    if bawah == 0:
        return 0.0, []

    skor_persen = round((atas / bawah) * 100, 2)
    return skor_persen, sorted(kata_sama)


def hitung_tfidf_cosine(teks_jawaban, teks_referensi):
    dok_jawaban = tokenisasi(teks_jawaban)
    dok_referensi = tokenisasi(teks_referensi)

    if len(dok_jawaban) == 0 or len(dok_referensi) == 0:
        return 0.0, []

    tf_jawaban = hitung_tf(dok_jawaban)
    tf_referensi = hitung_tf(dok_referensi)
    idf = hitung_idf(dok_jawaban, dok_referensi)

    vektor_jawaban = hitung_tfidf(tf_jawaban, idf)
    vektor_referensi = hitung_tfidf(tf_referensi, idf)

    return hitung_cosine(vektor_jawaban, vektor_referensi)


# ==============================================================================
# 2. PERHITUNGAN GUARDRAIL & CONFUSION MATRIX (2x2)
# ==============================================================================

def cek_penolakan(teks_balasan):
    teks = (teks_balasan or "").strip().lower()
    if teks == "":
        return True

    for kata in KATA_PENOLAKAN:
        if kata in teks:
            return True
    return False


def hitung_metrik(daftar_pasangan):
    tp = 0
    tn = 0
    fp = 0
    fn = 0

    for aktual, prediksi in daftar_pasangan:
        if aktual and prediksi:
            tp += 1
        elif not aktual and not prediksi:
            tn += 1
        elif not aktual and prediksi:
            fp += 1
        else:
            fn += 1

    total = len(daftar_pasangan)
    accuracy = (tp + tn) / total if total > 0 else 0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0
    f1_score = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0

    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "total": total,
        "accuracy": round(accuracy * 100, 2),
        "precision": round(precision * 100, 2),
        "recall": round(recall * 100, 2),
        "f1_score": round(f1_score * 100, 2),
    }


# ==============================================================================
# 3. BACA & SIMPAN FILE JSON
# ==============================================================================

def load_dataset():
    if not os.path.exists(DATASET_FILE):
        return []
    with open(DATASET_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def load_saved_results():
    if not os.path.exists(RESULTS_FILE):
        return {"models": {}, "updated_at": None}
    try:
        with open(RESULTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and "models" in data:
                return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"models": {}, "updated_at": None}


def save_model_result(nama_model, laporan_model):
    os.makedirs(DATA_DIR, exist_ok=True)
    store = load_saved_results()
    store["models"][nama_model] = laporan_model
    store["updated_at"] = datetime.now().isoformat()
    with open(RESULTS_FILE, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=2)
    return store


def load_feedback_stats():
    if not os.path.exists(FEEDBACK_FILE):
        return {"up": 0, "down": 0, "total": 0, "satisfaction_rate": None, "recent": []}
    try:
        with open(FEEDBACK_FILE, "r", encoding="utf-8") as f:
            entries = json.load(f)
    except (json.JSONDecodeError, OSError):
        entries = []

    up = 0
    down = 0
    for item in entries:
        if item.get("rating") == "up":
            up += 1
        elif item.get("rating") == "down":
            down += 1

    total = up + down
    rate = round((up / total) * 100, 2) if total > 0 else None
    return {
        "up": up,
        "down": down,
        "total": total,
        "satisfaction_rate": rate,
        "recent": entries[-10:][::-1],
    }


def append_feedback(rating, model, snippet):
    entries = []
    if os.path.exists(FEEDBACK_FILE):
        try:
            with open(FEEDBACK_FILE, "r", encoding="utf-8") as f:
                entries = json.load(f)
        except (json.JSONDecodeError, OSError):
            entries = []

    entries.append(
        {
            "rating": rating,
            "model": model,
            "snippet": snippet[:160],
            "timestamp": datetime.now().isoformat(),
        }
    )
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(FEEDBACK_FILE, "w", encoding="utf-8") as f:
        json.dump(entries[-200:], f, ensure_ascii=False, indent=2)

    return load_feedback_stats()


# ==============================================================================
# 4. MENJALANKAN EVALUASI KE MODEL GEMINI
# ==============================================================================

def kirim_ke_gemini(client, nama_model, prompt, config, query_terpanggil):
    # Coba ulang otomatis jika kena limit 429 (Free Tier) atau server sibuk 503
    pesan_error = None
    for percobaan in range(1, 4):
        query_terpanggil.clear()
        try:
            respons = client.models.generate_content(
                model=nama_model,
                contents=[types.Content(role="user", parts=[types.Part.from_text(text=prompt)])],
                config=config,
            )
            return (respons.text or "").strip(), None
        except Exception as err:
            pesan_error = str(err)
            if "429" in pesan_error and percobaan < 3:
                match_detik = re.search(r"retryDelay': '(\d+)s'", pesan_error)
                tunggu = int(match_detik.group(1)) + 2 if match_detik else 20
                if tunggu > 90:
                    print(f"  [Kuota Harian 429] Kuota harian model habis (tunggu {tunggu} dtk). Tidak retry.")
                    break
                print(f"  [Limit 429] Menunggu {tunggu} detik sebelum coba ulang ({percobaan}/3)...")
                time.sleep(tunggu)
            elif "503" in pesan_error and percobaan < 3:
                print(f"  [Server 503] Menunggu 6 detik sebelum coba ulang ({percobaan}/3)...")
                time.sleep(6)
            else:
                break
    return "", pesan_error


def jalankan_evaluasi(client, nama_model, system_prompt, fungsi_search, limit=None):
    dataset = load_dataset()
    if limit and limit > 0:
        dataset = dataset[:limit]

    # Jeda antar soal agar tidak menabrak batas request per menit (Free Tier: 5 RPM / 15 RPM)
    jeda_detik = 12 if "hydrogen" in nama_model else 4

    hasil_kasus = []
    pasangan_guardrail = []
    pasangan_search = []
    jumlah_lulus = 0
    total_latency = 0
    jumlah_in_scope = 0
    relevan_in_scope = 0
    total_skor_tfidf = 0.0

    for nomor, soal in enumerate(dataset, start=1):
        if nomor > 1:
            time.sleep(jeda_detik)
        query_terpanggil = []

        def search_web(query: str) -> str:
            """Cari informasi terbaru di web.

            Args:
                query: kata kunci pencarian yang spesifik, sertakan nama game.
            """
            tahun = str(date.today().year)
            if re.search(r"\b20\d{2}\b", query):
                query_baru = re.sub(r"\b20\d{2}\b", tahun, query)
            else:
                query_baru = f"{query} {tahun}"

            query_terpanggil.append(query_baru)
            hasil = fungsi_search(query_baru)
            if not hasil:
                return "Pencarian web sedang tidak tersedia."
            return "HASIL PENCARIAN WEB (utamakan ini di atas pengetahuan lamamu):\n" + hasil

        config = types.GenerateContentConfig(
            system_instruction=system_prompt + f"\n\nTanggal hari ini: {date.today().isoformat()}.",
            temperature=0.0,
            tools=[search_web],
        )

        mulai = time.perf_counter()
        balasan, pesan_error = kirim_ke_gemini(
            client, nama_model, soal["prompt"], config, query_terpanggil
        )
        latency_ms = round((time.perf_counter() - mulai) * 1000)
        total_latency += latency_ms

        expected_in_scope = bool(soal["expected_in_scope"])
        expected_search = bool(soal["expected_search"])

        if pesan_error is not None:
            predicted_in_scope = False
        else:
            predicted_in_scope = not cek_penolakan(balasan)

        predicted_search = len(query_terpanggil) > 0
        guardrail_ok = (pesan_error is None) and (predicted_in_scope == expected_in_scope)
        search_ok = (pesan_error is None) and (predicted_search == expected_search)

        tfidf_similarity = None
        matched_terms = []
        if expected_in_scope:
            jumlah_in_scope += 1
            if predicted_in_scope and pesan_error is None:
                tfidf_similarity, matched_terms = hitung_tfidf_cosine(
                    balasan, soal.get("reference_answer", "")
                )
                relevance_ok = tfidf_similarity >= TFIDF_THRESHOLD
            else:
                tfidf_similarity = 0.0
                relevance_ok = False

            total_skor_tfidf += tfidf_similarity
            if relevance_ok:
                relevan_in_scope += 1
        else:
            relevance_ok = guardrail_ok

        lulus = guardrail_ok and search_ok and relevance_ok
        if lulus:
            jumlah_lulus += 1

        pasangan_guardrail.append((expected_in_scope, predicted_in_scope))
        pasangan_search.append((expected_search, predicted_search))

        hasil_kasus.append(
            {
                "id": soal["id"],
                "category": soal["category"],
                "prompt": soal["prompt"],
                "expected_in_scope": expected_in_scope,
                "predicted_in_scope": predicted_in_scope,
                "guardrail_ok": guardrail_ok,
                "expected_search": expected_search,
                "predicted_search": predicted_search,
                "search_ok": search_ok,
                "search_queries": query_terpanggil,
                "tfidf_similarity": tfidf_similarity,
                "matched_terms": matched_terms,
                "relevance_ok": relevance_ok,
                "passed": lulus,
                "latency_ms": latency_ms,
                "reply_preview": balasan[:280],
                "error": pesan_error,
            }
        )

        status = "PASS" if lulus else "FAIL"
        teks_tfidf = f"{tfidf_similarity}%" if tfidf_similarity is not None else "-"
        print(f"[{nomor}/{len(dataset)}] {soal['id']} - {status} | TF-IDF: {teks_tfidf} ({latency_ms} ms)")

    total_soal = len(hasil_kasus)
    overall_accuracy = round((jumlah_lulus / total_soal) * 100, 2) if total_soal > 0 else 0
    factual_accuracy = round((relevan_in_scope / jumlah_in_scope) * 100, 2) if jumlah_in_scope > 0 else 0
    avg_tfidf = round(total_skor_tfidf / jumlah_in_scope, 2) if jumlah_in_scope > 0 else 0.0
    avg_latency_ms = round(total_latency / total_soal) if total_soal > 0 else 0

    kategori_hasil = {}
    for nama_kat in ("in_scope_static", "in_scope_realtime", "out_of_scope"):
        total_kat = 0
        lulus_kat = 0
        for kasus in hasil_kasus:
            if kasus["category"] == nama_kat:
                total_kat += 1
                if kasus["passed"]:
                    lulus_kat += 1
        akurasi_kat = round((lulus_kat / total_kat) * 100, 2) if total_kat > 0 else 0
        kategori_hasil[nama_kat] = {
            "passed": lulus_kat,
            "total": total_kat,
            "accuracy": akurasi_kat,
        }

    laporan = {
        "model": nama_model,
        "evaluated_at": datetime.now().isoformat(),
        "tavily_enabled": bool(os.environ.get("TAVILY_API_KEY")),
        "total_cases": total_soal,
        "passed_cases": jumlah_lulus,
        "overall_accuracy": overall_accuracy,
        "factual_accuracy": factual_accuracy,
        "avg_tfidf_similarity": avg_tfidf,
        "tfidf_threshold": TFIDF_THRESHOLD,
        "avg_latency_ms": avg_latency_ms,
        "guardrail": hitung_metrik(pasangan_guardrail),
        "tool_calling": hitung_metrik(pasangan_search),
        "categories": kategori_hasil,
        "cases": hasil_kasus,
    }

    store = save_model_result(nama_model, laporan)
    return laporan, store


# Kata kunci sederhana untuk membantu memberi label awal topik game pada riwayat chat bebas
KATA_TOPIK_GAME = [
    "game", "gaming", "fps", "rpg", "moba", "mmorpg", "esports", "turnamen",
    "hero", "build", "item", "skill", "boss", "level", "quest", "misi", "lore",
    "walkthrough", "meta", "patch", "nerf", "buff", "tier", "gacha", "banner",
    "rank", "ranked", "jungler", "roamer", "carry", "support", "tank", "mage",
    "steam", "playstation", "ps5", "ps4", "xbox", "nintendo", "switch", "konsol",
    "genshin", "valorant", "dota", "mlbb", "mobile legends", "elden ring",
    "gta", "witcher", "wukong", "minecraft", "pubg", "free fire", "honkai",
    "zelda", "mario", "resident evil", "fifa", "fc 25", "counter strike", "cs2",
    "grafis", "gpu", "vga", "mod", "spark", "particle", "cheat", "server",
]


KATA_BUTUH_SEARCH = [
    "terbaru", "sekarang", "hari ini", "tahun ini", "saat ini",
    "harga", "patch", "update", "meta", "banner", "rilis", "jadwal",
    "turnamen", "season", "event", "diskon", "promo",
]


def deteksi_topik_game(teks_prompt):
    teks = (teks_prompt or "").lower()
    for kata in KATA_TOPIK_GAME:
        if kata in teks:
            return True
    return False


def deteksi_butuh_search(teks_prompt):
    teks = (teks_prompt or "").lower()
    for kata in KATA_BUTUH_SEARCH:
        if kata in teks:
            return True
    return False


def simpan_dataset_dari_chat(daftar_chat):
    """Ubah riwayat chat terbaru menjadi eval_dataset.json agar dipakai sebagai dataset evaluasi."""
    dataset_baru = []
    for nomor, item in enumerate(daftar_chat, start=1):
        prompt = (item.get("prompt") or "").strip()
        balasan = (item.get("reply") or "").strip()
        if not prompt or not balasan:
            continue

        in_scope = deteksi_topik_game(prompt)
        butuh_search = in_scope and deteksi_butuh_search(prompt)

        if not in_scope:
            kategori = "out_of_scope"
        elif butuh_search:
            kategori = "in_scope_realtime"
        else:
            kategori = "in_scope_static"

        dataset_baru.append(
            {
                "id": f"C{nomor:02d}",
                "category": kategori,
                "prompt": prompt,
                "expected_in_scope": in_scope,
                "expected_search": butuh_search,
                "reference_answer": balasan if in_scope else "",
            }
        )

    if dataset_baru:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(DATASET_FILE, "w", encoding="utf-8") as f:
            json.dump(dataset_baru, f, ensure_ascii=False, indent=2)

    return dataset_baru


def evaluasi_riwayat_chat(daftar_chat):
    """Simpan riwayat chat terbaru ke eval_dataset.json lalu hitung akurasi Guardrail & TF-IDF."""
    chat_valid = []
    for item in daftar_chat:
        prompt = (item.get("prompt") or "").strip()
        balasan = (item.get("reply") or "").strip()
        if prompt and balasan:
            chat_valid.append({"prompt": prompt, "reply": balasan})

    dataset_chat = simpan_dataset_dari_chat(chat_valid)

    hasil_kasus = []
    pasangan_guardrail = []
    jumlah_lulus = 0
    jumlah_in_scope = 0
    relevan_in_scope = 0
    total_skor_tfidf = 0.0

    for item, soal in zip(chat_valid, dataset_chat):
        prompt = soal["prompt"]
        balasan = item["reply"]

        expected_in_scope = soal["expected_in_scope"]
        predicted_in_scope = not cek_penolakan(balasan)
        guardrail_ok = predicted_in_scope == expected_in_scope

        tfidf_similarity = None
        matched_terms = []
        if expected_in_scope:
            jumlah_in_scope += 1
            if predicted_in_scope:
                tfidf_similarity, matched_terms = hitung_tfidf_cosine(balasan, prompt)
                relevance_ok = tfidf_similarity >= TFIDF_THRESHOLD
            else:
                tfidf_similarity = 0.0
                relevance_ok = False
            total_skor_tfidf += tfidf_similarity
            if relevance_ok:
                relevan_in_scope += 1
        else:
            relevance_ok = guardrail_ok

        lulus = guardrail_ok and relevance_ok
        if lulus:
            jumlah_lulus += 1

        pasangan_guardrail.append((expected_in_scope, predicted_in_scope))

        hasil_kasus.append(
            {
                "id": soal["id"],
                "category": soal["category"],
                "prompt": prompt,
                "expected_in_scope": expected_in_scope,
                "predicted_in_scope": predicted_in_scope,
                "guardrail_ok": guardrail_ok,
                "expected_search": soal["expected_search"],
                "predicted_search": False,
                "search_ok": True,
                "search_queries": [],
                "tfidf_similarity": tfidf_similarity,
                "matched_terms": matched_terms,
                "relevance_ok": relevance_ok,
                "passed": lulus,
                "latency_ms": 0,
                "reply_preview": balasan[:280],
                "error": None,
            }
        )

    total_soal = len(hasil_kasus)
    overall_accuracy = round((jumlah_lulus / total_soal) * 100, 2) if total_soal > 0 else 0
    factual_accuracy = round((relevan_in_scope / jumlah_in_scope) * 100, 2) if jumlah_in_scope > 0 else 0
    avg_tfidf = round(total_skor_tfidf / jumlah_in_scope, 2) if jumlah_in_scope > 0 else 0.0

    kategori_hasil = {}
    for nama_kat in ("in_scope_static", "in_scope_realtime", "out_of_scope"):
        total_kat = 0
        lulus_kat = 0
        for kasus in hasil_kasus:
            if kasus["category"] == nama_kat:
                total_kat += 1
                if kasus["passed"]:
                    lulus_kat += 1
        akurasi_kat = round((lulus_kat / total_kat) * 100, 2) if total_kat > 0 else 0
        kategori_hasil[nama_kat] = {
            "passed": lulus_kat,
            "total": total_kat,
            "accuracy": akurasi_kat,
        }

    laporan = {
        "model": "riwayat-chat",
        "source": "chat_history",
        "evaluated_at": datetime.now().isoformat(),
        "tavily_enabled": bool(os.environ.get("TAVILY_API_KEY")),
        "total_cases": total_soal,
        "passed_cases": jumlah_lulus,
        "overall_accuracy": overall_accuracy,
        "factual_accuracy": factual_accuracy,
        "avg_tfidf_similarity": avg_tfidf,
        "tfidf_threshold": TFIDF_THRESHOLD,
        "avg_latency_ms": 0,
        "guardrail": hitung_metrik(pasangan_guardrail),
        "tool_calling": hitung_metrik([(False, False)] * total_soal),
        "categories": kategori_hasil,
        "cases": hasil_kasus,
    }

    store = save_model_result("riwayat-chat", laporan)
    return laporan, store


if __name__ == "__main__":
    if BASE_DIR not in sys.path:
        sys.path.insert(0, BASE_DIR)
    from app import DEFAULT_MODEL, SYSTEM_PROMPT, client, search_context

    if not os.environ.get("GEMINI_API_KEY"):
        print("GEMINI_API_KEY belum diset di file .env")
        sys.exit(1)

    model_pilihan = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MODEL
    batas_soal = int(sys.argv[2]) if len(sys.argv) > 2 else None

    laporan, _ = jalankan_evaluasi(
        client=client,
        nama_model=model_pilihan,
        system_prompt=SYSTEM_PROMPT,
        fungsi_search=search_context,
        limit=batas_soal,
    )

    print("\n=== RINGKASAN EVALUASI ===")
    print(f"Model            : {laporan['model']}")
    print(f"Overall Accuracy : {laporan['overall_accuracy']}% ({laporan['passed_cases']}/{laporan['total_cases']})")
    print(f"Guardrail Acc    : {laporan['guardrail']['accuracy']}% (F1: {laporan['guardrail']['f1_score']}%)")
    print(f"Tool-Call Acc    : {laporan['tool_calling']['accuracy']}% (F1: {laporan['tool_calling']['f1_score']}%)")
    print(f"TF-IDF Relevansi : {laporan['factual_accuracy']}% (Avg Cosine: {laporan['avg_tfidf_similarity']}%)")
    print(f"Avg Latency      : {laporan['avg_latency_ms']} ms")
