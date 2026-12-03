import os
import urllib.error

import pytest

from app.models.reference import Exon, GeneReference
from app.services import fetch_reference as fr
from app.services.fetch_reference import fetch_gene_reference, fetch_region_sequences

# -----------------------------
# Ensembl のレスポンスを模したデータ（- 鎖の遺伝子、エクソン2つ）
# -----------------------------
GENE = {
    "id": "ENSG00000000001",
    "display_name": "TESTG",
    "seq_region_name": "17",
    "strand": -1,
    "assembly_name": "GRCh38",
    "Transcript": [
        {"id": "ENST00000000002", "version": 1, "is_canonical": 0, "Exon": []},
        {
            "id": "ENST00000000001",
            "version": 3,
            "is_canonical": 1,
            # 転写産物の順（- 鎖なので座標は降順）
            "Exon": [
                {"id": "ENSE2", "seq_region_name": "17", "start": 201, "end": 205},
                {"id": "ENSE1", "seq_region_name": "17", "start": 101, "end": 104},
            ],
        },
    ],
}
SEQUENCES = {
    "17:201..205:1": "acgta",
    "17:101..104:1": "GGCC",
}


def fake_request(method, path, body=None):
    if method == "GET" and path.startswith("/lookup/symbol/homo_sapiens/TESTG"):
        return GENE
    if method == "POST" and path == "/sequence/region/human":
        return [{"query": r, "seq": SEQUENCES[r]} for r in reversed(body["regions"])]
    raise AssertionError(f"unexpected request: {method} {path}")


@pytest.fixture
def mock_request(mocker):
    return mocker.patch.object(fr, "_request_json", side_effect=fake_request)


# -----------------------------
# 正常系
# -----------------------------
def test_fetch_gene_reference_builds_exons(mock_request, tmp_path):
    ref = fetch_gene_reference("TESTG", cache_dir=tmp_path)

    # 全項目を比較する（項目を個別に assert すると、追加時に確認漏れが起きる）
    assert ref == GeneReference(
        gene="TESTG",
        gene_id="ENSG00000000001",
        transcript_id="ENST00000000001.3",
        assembly="GRCh38",
        chrom="17",
        strand=-1,
        # ゲノム座標の昇順に並び、rank は転写産物の順を保持
        # 配列は forward strand・大文字。レスポンス順が入れ替わっても対応がずれない
        exons=[
            Exon(exon_id="ENSE1", rank=2, chrom="17", start=101, end=104, sequence="GGCC"),
            Exon(exon_id="ENSE2", rank=1, chrom="17", start=201, end=205, sequence="ACGTA"),
        ],
    )


def test_fetch_gene_reference_uses_cache(mock_request, tmp_path):
    first = fetch_gene_reference("TESTG", cache_dir=tmp_path)
    calls = mock_request.call_count

    second = fetch_gene_reference("testg", cache_dir=tmp_path)

    assert mock_request.call_count == calls  # 2回目は通信しない
    assert second == first
    assert (tmp_path / "GRCh38" / "TESTG.json").exists()


def test_fetch_region_sequences_batches(mocker):
    regions = [f"1:{i}..{i}:1" for i in range(1, 121)]
    mock = mocker.patch.object(
        fr,
        "_request_json",
        side_effect=lambda m, p, body: [{"query": r, "seq": "A"} for r in body["regions"]],
    )

    result = fetch_region_sequences(regions)

    assert len(result) == 120
    assert [len(c.args[2]["regions"]) for c in mock.call_args_list] == [50, 50, 20]


# -----------------------------
# 異常系
# -----------------------------
@pytest.mark.parametrize("status", [400, 404])
def test_unknown_gene_raises(mocker, tmp_path, status):
    error = urllib.error.HTTPError("url", status, "Not Found", {}, None)
    mocker.patch.object(fr, "_request_json", side_effect=error)

    with pytest.raises(ValueError, match="not found"):
        fetch_gene_reference("NOSUCHGENE", cache_dir=tmp_path)


def test_server_error_is_not_reported_as_unknown_gene(mocker, tmp_path):
    # 500 などのサーバー側の障害を「遺伝子が無い」と誤って伝えない
    error = urllib.error.HTTPError("url", 500, "Server Error", {}, None)
    mocker.patch.object(fr, "_request_json", side_effect=error)

    with pytest.raises(urllib.error.HTTPError):
        fetch_gene_reference("TESTG", cache_dir=tmp_path)


def test_invalid_bases_raise(mocker, tmp_path):
    def bad_bases(method, path, body=None):
        if method == "GET":
            return GENE
        return [{"query": r, "seq": "X" * len(SEQUENCES[r])} for r in body["regions"]]

    mocker.patch.object(fr, "_request_json", side_effect=bad_bases)

    with pytest.raises(ValueError, match="invalid bases"):
        fetch_gene_reference("TESTG", cache_dir=tmp_path)
    assert not (tmp_path / "GRCh38" / "TESTG.json").exists()


def test_missing_region_in_response_raises(mocker, tmp_path):
    # 2つ頼んだのに1つしか返ってこない
    def one_missing(method, path, body=None):
        if method == "GET":
            return GENE
        r = body["regions"][0]
        return [{"query": r, "seq": SEQUENCES[r]}]

    mocker.patch.object(fr, "_request_json", side_effect=one_missing)

    with pytest.raises(ValueError, match="no sequence for regions"):
        fetch_gene_reference("TESTG", cache_dir=tmp_path)


def test_canonical_transcript_without_exons_raises(mocker, tmp_path):
    transcript = {**GENE["Transcript"][1], "Exon": []}
    gene = {**GENE, "Transcript": [transcript]}
    mocker.patch.object(fr, "_request_json", return_value=gene)

    with pytest.raises(ValueError, match="no exons"):
        fetch_gene_reference("TESTG", cache_dir=tmp_path)


def test_sequence_length_mismatch_raises(mocker, tmp_path):
    def short_seq(method, path, body=None):
        if method == "GET":
            return GENE
        return [{"query": r, "seq": "A"} for r in body["regions"]]

    mocker.patch.object(fr, "_request_json", side_effect=short_seq)

    with pytest.raises(ValueError, match="length mismatch"):
        fetch_gene_reference("TESTG", cache_dir=tmp_path)
    assert not (tmp_path / "GRCh38" / "TESTG.json").exists()  # 不正なデータはキャッシュしない


def test_no_canonical_transcript_raises(mocker, tmp_path):
    gene = {**GENE, "Transcript": [GENE["Transcript"][0]]}
    mocker.patch.object(fr, "_request_json", return_value=gene)

    with pytest.raises(ValueError, match="canonical"):
        fetch_gene_reference("TESTG", cache_dir=tmp_path)


# -----------------------------
# 実際の Ensembl に接続するテスト（ENSEMBL_LIVE=1 のときだけ実行）
# -----------------------------
@pytest.mark.skipif(os.environ.get("ENSEMBL_LIVE") != "1", reason="set ENSEMBL_LIVE=1 to run")
def test_live_tp53(tmp_path):
    ref = fetch_gene_reference("TP53", cache_dir=tmp_path)

    assert ref.chrom == "17"
    assert ref.strand == -1
    assert ref.transcript_id.startswith("ENST00000269305")  # MANE Select
    assert len(ref.exons) == 11
    assert all(len(e.sequence) == e.end - e.start + 1 for e in ref.exons)
