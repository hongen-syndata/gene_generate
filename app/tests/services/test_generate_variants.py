import random

import pytest

from app.models.reference import Exon, GeneReference
from app.models.synthetic_variant import SyntheticVariant, VariantSpec
from app.services.generate_variants import TRANSITION, generate_variants


# -----------------------------
# テスト用のリファレンス
# -----------------------------
def make_reference(*exon_seqs: str, starts: list[int] | None = None) -> GeneReference:
    starts = starts or [1001 + i * 100_000 for i in range(len(exon_seqs))]
    exons = [
        Exon(
            exon_id=f"E{i}",
            rank=i + 1,
            chrom="1",
            start=start,
            end=start + len(seq) - 1,
            sequence=seq,
        )
        for i, (seq, start) in enumerate(zip(exon_seqs, starts, strict=True))
    ]
    return GeneReference(
        gene="TESTG",
        gene_id="ENSG0",
        transcript_id="ENST0.1",
        assembly="GRCh38",
        chrom="1",
        strand=1,
        exons=exons,
    )


def random_seq(length: int, seed: int) -> str:
    rng = random.Random(seed)
    return "".join(rng.choice("ACGT") for _ in range(length))


def ref_bases(reference: GeneReference, pos: int, length: int) -> str:
    """ゲノム座標 pos から length 塩基を、1 つのエクソン内から取り出す（またぐなら失敗）。"""
    for exon in reference.exons:
        if exon.start <= pos and pos + length - 1 <= exon.end:
            idx = pos - exon.start
            return exon.sequence[idx : idx + length]
    raise AssertionError(f"pos {pos}..{pos + length - 1} is not inside a single exon")


# 2 エクソン・計 100kb。統計的な性質を見るのに十分な大きさ
LARGE_REF = make_reference(random_seq(50_000, seed=1), random_seq(50_000, seed=2))


# -----------------------------
# 再現性
# -----------------------------
def test_same_seed_gives_same_variants():
    # Arrange
    spec = VariantSpec(count=50)

    # Act
    first = generate_variants(LARGE_REF, spec, seed=42)
    second = generate_variants(LARGE_REF, spec, seed=42)

    # Assert
    assert first == second


def test_different_seed_gives_different_variants():
    spec = VariantSpec(count=50)

    assert generate_variants(LARGE_REF, spec, seed=1) != generate_variants(LARGE_REF, spec, seed=2)


# -----------------------------
# 数
# -----------------------------
def test_count_defaults_to_density():
    # 7,500bp / 1,500bp = 5 か所
    reference = make_reference(random_seq(5_000, seed=3), random_seq(2_500, seed=4))

    variants = generate_variants(reference, VariantSpec(), seed=0)

    assert len(variants) == 5


def test_short_reference_gets_at_least_one_variant():
    reference = make_reference(random_seq(300, seed=5))

    assert len(generate_variants(reference, VariantSpec(), seed=0)) == 1


def test_explicit_count():
    assert len(generate_variants(LARGE_REF, VariantSpec(count=7), seed=0)) == 7


# -----------------------------
# 必ず成り立つ性質（大量に作って全件確認）
# -----------------------------
@pytest.fixture(scope="module")
def many_variants():
    return generate_variants(LARGE_REF, VariantSpec(count=2_000), seed=123)


def test_ref_matches_reference_and_stays_in_one_exon(many_variants):
    for v in many_variants:
        # 挿入は pos+1 の手前に入るので、pos+1 もエクソン内であること
        span = len(v.ref) + (1 if v.type == "INS" else 0)
        assert ref_bases(LARGE_REF, v.pos, span)[: len(v.ref)] == v.ref


def test_variants_are_sorted_and_separated(many_variants):
    positions = [v.pos for v in many_variants]
    assert positions == sorted(positions)

    for a, b in zip(many_variants, many_variants[1:], strict=False):
        assert b.pos - (a.pos + len(a.ref)) >= VariantSpec().min_distance


def test_vcf_representation(many_variants):
    for v in many_variants:
        if v.type == "SNV":
            assert len(v.ref) == len(v.alt) == 1 and v.ref != v.alt
        elif v.type == "INS":
            # アンカー + 挿入塩基。最後の挿入塩基がアンカーと違う＝左寄せ済み
            assert len(v.ref) == 1 and v.alt[0] == v.ref and len(v.alt) > 1
            assert v.alt[-1] != v.ref
        else:
            # アンカー + 削除塩基。最後の削除塩基がアンカーと違う＝左寄せ済み
            assert len(v.alt) == 1 and v.ref[0] == v.alt and len(v.ref) > 1
            assert v.ref[-1] != v.ref[0]


# -----------------------------
# 分布（初期値が実態に近い割合になっているか）
# -----------------------------
def test_type_ratio(many_variants):
    n = len(many_variants)
    ratio = {t: sum(v.type == t for v in many_variants) / n for t in ("SNV", "INS", "DEL")}

    assert ratio["SNV"] == pytest.approx(0.90, abs=0.03)
    assert ratio["INS"] == pytest.approx(0.05, abs=0.02)
    assert ratio["DEL"] == pytest.approx(0.05, abs=0.02)


def test_transition_transversion_ratio(many_variants):
    snvs = [v for v in many_variants if v.type == "SNV"]
    transitions = sum(TRANSITION[v.ref] == v.alt for v in snvs)
    transversions = len(snvs) - transitions

    assert transitions / transversions == pytest.approx(2.0, abs=0.3)


def test_indel_lengths(many_variants):
    lengths = [abs(len(v.alt) - len(v.ref)) for v in many_variants if v.type != "SNV"]

    assert max(lengths) <= VariantSpec().max_indel_length
    # 1bp が約半分で、最も多い
    assert lengths.count(1) / len(lengths) == pytest.approx(0.5, abs=0.12)
    assert lengths.count(1) == max(lengths.count(k) for k in set(lengths))


@pytest.mark.parametrize("vtype", ["SNV", "INS", "DEL"])
def test_single_type_spec(vtype):
    ratios = {"snv_ratio": 0.0, "ins_ratio": 0.0, "del_ratio": 0.0}
    ratios[f"{vtype.lower()}_ratio"] = 1.0

    variants = generate_variants(LARGE_REF, VariantSpec(count=100, **ratios), seed=0)

    assert {v.type for v in variants} == {vtype}


# -----------------------------
# 結果が 1 通りに決まる配列で、座標まで丸ごと比較
# -----------------------------
def test_snv_coordinates():
    # N 以外は 5 番目（idx=4）の A だけ。転位だけ起きる設定なので A>G に決まる
    reference = make_reference("NNNNANNNN", starts=[1001])
    spec = VariantSpec(count=1, snv_ratio=1.0, ins_ratio=0.0, del_ratio=0.0, ti_tv_ratio=1e12)

    variants = generate_variants(reference, spec, seed=0)

    assert variants == [SyntheticVariant(chrom="1", pos=1005, ref="A", alt="G", type="SNV")]


def test_deletion_coordinates():
    # 1bp 削除を置けるのは idx=4 のアンカー A と、その次の C だけ
    reference = make_reference("NNNNACNNNN", starts=[2001])
    spec = VariantSpec(
        count=1, snv_ratio=0.0, ins_ratio=0.0, del_ratio=1.0, max_indel_length=1
    )

    variants = generate_variants(reference, spec, seed=0)

    assert variants == [SyntheticVariant(chrom="1", pos=2005, ref="AC", alt="A", type="DEL")]


# -----------------------------
# 異常系
# -----------------------------
def test_ratios_must_sum_to_one():
    with pytest.raises(ValueError, match="sum to 1"):
        VariantSpec(snv_ratio=0.5, ins_ratio=0.1, del_ratio=0.1)


def test_too_many_variants_raises():
    reference = make_reference(random_seq(100, seed=6))

    with pytest.raises(ValueError, match="Could not place"):
        generate_variants(reference, VariantSpec(count=50), seed=0)


def test_empty_reference_raises():
    reference = make_reference("", starts=[1001])

    with pytest.raises(ValueError, match="no exon sequence"):
        generate_variants(reference, VariantSpec(), seed=0)
