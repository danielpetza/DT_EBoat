import base64
import json
import requests

API_BASE = "https://api.github.com"


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def load_json(repo: str, path: str, token: str, branch: str = "main") -> dict:
    url = f"{API_BASE}/repos/{repo}/contents/{path}"
    r = requests.get(url, headers=_headers(token), params={"ref": branch}, timeout=15)
    if r.status_code == 404:
        raise FileNotFoundError(f"File non ancora presente su GitHub: {path}")
    r.raise_for_status()
    raw = base64.b64decode(r.json()["content"]).decode("utf-8")
    return json.loads(raw)


def save_json(repo: str, path: str, payload: dict, token: str, message: str, branch: str = "main") -> str:
    url = f"{API_BASE}/repos/{repo}/contents/{path}"
    headers = _headers(token)

    sha = None
    check = requests.get(url, headers=headers, params={"ref": branch}, timeout=15)
    if check.status_code == 200:
        sha = check.json()["sha"]
    elif check.status_code != 404:
        check.raise_for_status()

    encoded = base64.b64encode(
        json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    ).decode("ascii")

    body = {"message": message, "content": encoded, "branch": branch}
    if sha:
        body["sha"] = sha

    put = requests.put(url, headers=headers, json=body, timeout=15)
    put.raise_for_status()
    return put.json()["commit"]["sha"][:7]

def list_json_files(repo: str, folder: str, token: str, branch: str = "main") -> list[str]:
    url = f"{API_BASE}/repos/{repo}/contents/{folder.strip('/')}"
    r = requests.get(url, headers=_headers(token), params={"ref": branch}, timeout=15)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    items = r.json()
    if not isinstance(items, list):
        return []
    return sorted(
        [it["path"] for it in items if it.get("type") == "file" and it.get("name", "").endswith(".json")],
        reverse=True,
    )