import requests

BASE_URL = "https://rotasabor.onrender.com"

# 1. Verifica rotas públicas
for rota in ["/", "/login", "/cliente", "/loja/cadastro", "/motoboy/cadastro"]:
    r = requests.get(BASE_URL + rota, timeout=15)
    print(f"GET {rota} -> {r.status_code}")

# 2. Testa login de Admin (substitua pela sua ADMIN_PASSWORD)
admin_sess = requests.Session()
r_admin = admin_sess.post(
    f"{BASE_URL}/api/login",
    json={"user": "admin", "password": "SUA_ADMIN_PASSWORD"},
    timeout=15,
)
print("Login Admin ->", r_admin.status_code, r_admin.json())

# 3. Consulta configuração e resumo financeiro
if r_admin.status_code == 200:
    print("Config ->", admin_sess.get(f"{BASE_URL}/api/admin/config", timeout=15).json())
    print("Financeiro ->", admin_sess.get(f"{BASE_URL}/api/admin/finance", timeout=15).json())
