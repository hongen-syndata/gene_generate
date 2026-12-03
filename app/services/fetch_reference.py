import json
import urllib.error
import urllib.request
from pathlib import Path

from app.models.reference import Exon, GeneReference

# Ensembl REST API（APIキー不要、上限 15 req/s）
ENSEMBL_BASE_URL = "https://rest.ensembl.org"
ASSEMBLY = "GRCh38"
# POST /sequence/region が 1 回で受け付ける最大リージョン数
MAX_REGIONS_PER_REQUEST = 50
TIMEOUT_SECONDS = 30

# 取得結果のキャッシュ先（.cache/ は .gitignore 済み）
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache" / "reference"

VALID_BASES = set("ACGTN")


# -----------------------------
# HTTP
# -----------------------------


def _request_json(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{ENSEMBL_BASE_URL}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as res:
        return json.loads(res.read().decode("utf-8"))


# -----------------------------
# Ensembl endpoints
# -----------------------------


def lookup_gene(symbol: str) -> dict:
    """遺伝子シンボルから、転写産物とエクソンを含む遺伝子情報を取得する。"""
    try:
        return _request_json("GET", f"/lookup/symbol/homo_sapiens/{symbol}?expand=1")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            raise ValueError(f"Gene not found in Ensembl: {symbol}") from e
        raise


def fetch_region_sequences(regions: list[str]) -> list[str]:
    """
    "17:7661779..7661800:1" 形式のリージョンの塩基配列を、入力と同じ順で返す。
    """
    sequences = []
    for i in range(0, len(regions), MAX_REGIONS_PER_REQUEST):
        batch = regions[i : i + MAX_REGIONS_PER_REQUEST]
        results = _request_json("POST", "/sequence/region/human", {"regions": batch})
        by_query = {r["query"]: r["seq"] for r in results}
        # 一部のリージョンだけ返らなかった場合に KeyError で落ちないよう、明示的に弾く
        missing = [region for region in batch if region not in by_query]
        if missing:
            raise ValueError(f"Ensembl returned no sequence for regions: {missing}")
        sequences.extend(by_query[region] for region in batch)
    return sequences


# -----------------------------
# Build GeneReference
# -----------------------------


def _canonical_transcript(gene: dict) -> dict:
    # Ensembl canonical は、MANE Select がある遺伝子では MANE Select と一致する
    for transcript in gene.get("Transcript", []):
        if transcript.get("is_canonical") == 1:
            return transcript
    raise ValueError(f"No canonical transcript for gene: {gene.get('display_name')}")


def _validate_exon_sequence(exon: Exon) -> None:
    expected = exon.end - exon.start + 1
    if len(exon.sequence) != expected:
        raise ValueError(
            f"Exon {exon.exon_id} length mismatch: expected {expected}, got {len(exon.sequence)}"
        )
    if not set(exon.sequence) <= VALID_BASES:
        raise ValueError(f"Exon {exon.exon_id} contains invalid bases")


def build_gene_reference(symbol: str) -> GeneReference:
    gene = lookup_gene(symbol)

    if gene.get("assembly_name") != ASSEMBLY:
        raise ValueError(f"Unexpected assembly: {gene.get('assembly_name')}")

    transcript = _canonical_transcript(gene)
    raw_exons = transcript.get("Exon", [])  # 転写産物の順（- 鎖では座標が降順）
    # エクソンが無いと空の GeneReference が検証をすり抜けて返ってしまう
    if not raw_exons:
        raise ValueError(f"Canonical transcript has no exons: {transcript.get('id')}")

    # 配列は常に forward strand で取る（VCF もゲノム forward 座標のため）
    regions = [f"{e['seq_region_name']}:{e['start']}..{e['end']}:1" for e in raw_exons]
    sequences = fetch_region_sequences(regions)

    exons = [
        Exon(
            exon_id=e["id"],
            rank=rank,
            chrom=e["seq_region_name"],
            start=e["start"],
            end=e["end"],
            sequence=seq.upper(),
        )
        for rank, (e, seq) in enumerate(zip(raw_exons, sequences, strict=True), start=1)
    ]
    for exon in exons:
        _validate_exon_sequence(exon)

    return GeneReference(
        gene=gene["display_name"],
        gene_id=gene["id"],
        transcript_id=f"{transcript['id']}.{transcript['version']}",
        assembly=ASSEMBLY,
        chrom=gene["seq_region_name"],
        strand=gene["strand"],
        exons=sorted(exons, key=lambda x: x.start),
    )


# -----------------------------
# Public API (with cache)
# -----------------------------


def fetch_gene_reference(symbol: str, cache_dir: Path = DEFAULT_CACHE_DIR) -> GeneReference:
    """
    遺伝子の canonical 転写産物のエクソン配列を返す。
    一度取得したものはローカルにキャッシュし、以降は通信しない。
    """
    cache_path = Path(cache_dir) / ASSEMBLY / f"{symbol.upper()}.json"

    if cache_path.exists():
        return GeneReference.model_validate_json(cache_path.read_text(encoding="utf-8"))

    reference = build_gene_reference(symbol)

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(reference.model_dump_json(indent=2), encoding="utf-8")
    return reference
