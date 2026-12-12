"""仅核已安装Windows/Linux加密依赖，记录许可/源声明/RECORD哈希，无安装。"""
import base64
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
output=ROOT/"docs/evidence/KCE-013-crypto-audit.json"
assert not output.exists()
windows=metadata.distribution("cryptography")
linux=next(d for d in metadata.distributions(path=[str(ROOT/"runtime/g0/linux-bm/site")]) if d.metadata["Name"]=="cryptography")
records=[]
for platform,d in (("windows",windows),("linux",linux)):
    files=[]
    for entry in d.files:
        if entry.hash:
            raw=d.locate_file(entry).read_bytes()
            calculated=base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
            assert entry.hash.mode=="sha256" and calculated==entry.hash.value,str(entry)
            files.append(dict(path=str(entry),sha256=hashlib.sha256(raw).hexdigest()))
    assert d.version=="50.0.2" and d.metadata["License-Expression"]=="Apache-2.0 OR BSD-3-Clause"
    records.append(dict(platform=platform,version=d.version,license=d.metadata["License-Expression"],files=files,
        project_urls=d.metadata.get_all("Project-URL")))
locks={name:hashlib.sha256((ROOT/"docs/evidence"/name).read_bytes()).hexdigest() for name in ("G0-requirements.lock","G0-linux-requirements.lock")}
for name in locks:assert "cryptography==50.0.2" in (ROOT/"docs/evidence"/name).read_text(encoding="utf-8")
with output.open("x",encoding="utf-8") as f:json.dump(dict(records=records,locks=locks,installed_nothing=True,
    api_reference="https://cryptography.io/en/50.0.2/hazmat/primitives/aead/",allowed_use="AESGCM256 encrypt/decrypt, 12 random nonce, full tag, version+domain AAD",
    scope="G0 source lock and distribution RECORD comparison; not an independent supply-chain attestation or new package installation"),f,ensure_ascii=False,indent=2)
print(json.dumps(dict(verified_files=[len(r["files"]) for r in records],versions=[r["version"] for r in records])))
