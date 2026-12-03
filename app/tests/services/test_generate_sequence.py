# tests/test_sequence.py
import pytest

from app.models.sequence import SequenceResult
from app.models.snp import SNP
from app.services.generate_sequence import (
    apply_variant,
    generate_sequence,
    handle_deletion,
    handle_substitution,
    to_fasta,
)

# generate_sequence 内の window と一致させる
WINDOW = 150


# -----------------------------
# handle_substitution のテスト
# -----------------------------
def test_handle_substitution():
    # Arrange
    ref_seq = "ATCG"
    idx = 1
    ref = "T"
    alt = "G"

    # Act
    result = handle_substitution(ref_seq, idx, ref, alt)

    # Assert
    assert result == "AGCG"


# -----------------------------
# handle_deletion のテスト
# -----------------------------
def test_handle_deletion():
    # Arrange
    ref_seq = "ATCG"
    idx = 2
    ref = "C"
    alt = "-"

    # Act
    result = handle_deletion(ref_seq, idx, ref, alt)

    # Assert
    assert result == "ATG"


# -----------------------------
# apply_variant の正常系
# -----------------------------
def test_apply_variant_substitution():
    # Arrange
    ref_seq = "AAAAA"

    # Act
    result = apply_variant(ref_seq, idx=2, ref="A", alt="T")

    # Assert
    assert result == "AATAA"


def test_apply_variant_deletion():
    # Arrange
    ref_seq = "ACTGA"

    # Act
    result = apply_variant(ref_seq, idx=1, ref="C", alt="-")

    # Assert
    assert result == "ATGA"


# -----------------------------
# apply_variant の異常系
# -----------------------------
def test_apply_variant_unsupported():
    # Arrange
    ref_seq = "AAAAA"

    # Act & Assert
    with pytest.raises(ValueError):
        apply_variant(ref_seq, idx=2, ref="A", alt="XYZ")  # 不正 ALT


@pytest.mark.parametrize("alt", ["T", "-"])
@pytest.mark.parametrize("idx", [-1, 5, 5266])
def test_apply_variant_index_out_of_range(idx, alt):
    # 範囲外の位置は黙って無変化/末尾追加にせず、必ずエラーにする
    with pytest.raises(ValueError, match="out of range"):
        apply_variant("AAAAA", idx=idx, ref="A", alt=alt)


# -----------------------------
# to_fasta のテスト
# -----------------------------
def test_to_fasta():
    # Arrange
    header = "TEST"
    sequence = "ATCGATCG"
    line_width = 4

    # Act
    result = to_fasta(header, sequence, line_width)

    # Assert
    assert result == ">TEST\nATCG\nATCG"


# -----------------------------
# generate_sequence のテスト（LLM モック）
# -----------------------------
def _fasta_body(fasta: str) -> str:
    return "".join(fasta.split("\n")[1:])


def test_generate_sequence(mocker):
    # Arrange
    # pos は cDNA 番号（配列長より大きい値）。変異は配列中央に適用されるべき
    snp = SNP(
        gene="BRCA1",
        chrom="17",
        pos=5266,
        ref="C",
        alt="T",
        type="substitution",
    )

    # LLM の返り値をモック: 中央だけ C、両側は A（2 * WINDOW + 1 = 301bp）
    ref_seq = "A" * WINDOW + "C" + "A" * WINDOW
    mocker.patch("app.services.generate_sequence.call_llm", return_value=ref_seq)

    # Act
    result = generate_sequence(snp)

    # Assert
    assert isinstance(result, SequenceResult)

    # REF FASTA
    assert result.fasta_ref.startswith(">BRCA1_REF")
    assert _fasta_body(result.fasta_ref) == ref_seq

    # ALT FASTA: 中央の C が T に置換されている
    assert result.fasta_alt.startswith(">BRCA1_ALT")
    assert _fasta_body(result.fasta_alt) == "A" * WINDOW + "T" + "A" * WINDOW


def test_generate_sequence_deletion(mocker):
    # 削除でも中央の 1 塩基が消え、ALT は REF より 1 塩基短くなる
    snp = SNP(gene="BRCA1", chrom="17", pos=5266, ref="C", alt="-", type="deletion")
    ref_seq = "A" * WINDOW + "C" + "G" * WINDOW
    mocker.patch("app.services.generate_sequence.call_llm", return_value=ref_seq)

    result = generate_sequence(snp)

    assert _fasta_body(result.fasta_alt) == "A" * WINDOW + "G" * WINDOW
