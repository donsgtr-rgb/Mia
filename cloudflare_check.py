"""Cek cepat koneksi Cloudflare Workers AI. Jalankan dari folder yang sama dengan gemini_chat.py:

    python3 cloudflare_check.py

Kunci dibaca dari .env / environment dan tidak pernah dicetak.
"""
import gemini_chat as g

token, account = g.get_cloudflare_config()
print("CLOUDFLARE_API_TOKEN :", "terisi" if token else "KOSONG")
print("CLOUDFLARE_ACCOUNT_ID:", "terisi" if account else "KOSONG")
if not (token and account):
    raise SystemExit("Isi dulu .env (lihat env.example).")

try:
    reply = g.ask_llm("Balas satu kalimat pendek: halo dari Cloudflare.", provider="cloudflare")
    print("BERHASIL. Balasan model:", reply)
except Exception as exc:
    print("GAGAL:", g.scrub_secrets(str(exc)))
    print("Petunjuk: token harus punya izin 'Workers AI' (Read), dan Account ID harus milik akun yang sama.")
