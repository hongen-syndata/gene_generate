import random

from app.models.reference import Exon, GeneReference
from app.models.synthetic_variant import SyntheticVariant, VariantSpec

BASES = "ACGT"
# 転位（プリン同士・ピリミジン同士の置換）の相手
TRANSITION = {"A": "G", "G": "A", "C": "T", "T": "C"}
# 1 つの変異を置くまでに位置を引き直す上限（詰め込みすぎで無限ループしないため）
MAX_ATTEMPTS_PER_VARIANT = 1000


# -----------------------------
# 数・種類・長さ・位置の抽選
# -----------------------------


def _variant_count(total_bp: int, spec: VariantSpec) -> int:
    if spec.count is not None:
        return spec.count
    return max(1, round(total_bp / spec.bp_per_variant))


def _pick_type(rng: random.Random, spec: VariantSpec) -> str:
    weights = [spec.snv_ratio, spec.ins_ratio, spec.del_ratio]
    return rng.choices(["SNV", "INS", "DEL"], weights=weights)[0]


def _indel_length(rng: random.Random, spec: VariantSpec) -> int:
    # max_indel_length で打ち切った幾何分布
    lengths = range(1, spec.max_indel_length + 1)
    p = spec.indel_length_p
    weights = [(1 - p) ** (k - 1) * p for k in lengths]
    return rng.choices(lengths, weights=weights)[0]


def _pick_position(rng: random.Random, exons: list[Exon], total_bp: int) -> tuple[Exon, int]:
    # エクソンの長さに比例させ、エクソン内のどの塩基も同じ確率で選ばれるようにする
    offset = rng.randrange(total_bp)
    for exon in exons:
        if offset < len(exon.sequence):
            return exon, offset
        offset -= len(exon.sequence)
    raise AssertionError("offset out of range")  # total_bp が正しければ到達しない


# -----------------------------
# 種類ごとの変異の組み立て（作れない位置なら None を返し、位置を引き直す）
# -----------------------------


def _make_snv(rng, spec, exon, idx) -> SyntheticVariant | None:
    ref = exon.sequence[idx]
    if ref not in BASES:
        return None

    p_transition = spec.ti_tv_ratio / (spec.ti_tv_ratio + 1)
    if rng.random() < p_transition:
        alt = TRANSITION[ref]
    else:
        alt = rng.choice([b for b in BASES if b not in (ref, TRANSITION[ref])])

    return SyntheticVariant(chrom=exon.chrom, pos=exon.start + idx, ref=ref, alt=alt, type="SNV")


def _make_insertion(rng, spec, exon, idx) -> SyntheticVariant | None:
    # idx はアンカー。エクソン末尾の後ろへの挿入はエクソンの境目にかかるので作らない
    if idx >= len(exon.sequence) - 1:
        return None
    anchor = exon.sequence[idx]
    if anchor not in BASES:
        return None

    length = _indel_length(rng, spec)
    inserted = "".join(rng.choice(BASES) for _ in range(length - 1))
    # 最後の挿入塩基をアンカーと変えると、左にずらせない＝VCF の正規形（左寄せ）になる
    inserted += rng.choice([b for b in BASES if b != anchor])

    return SyntheticVariant(
        chrom=exon.chrom, pos=exon.start + idx, ref=anchor, alt=anchor + inserted, type="INS"
    )


def _make_deletion(rng, spec, exon, idx) -> SyntheticVariant | None:
    length = _indel_length(rng, spec)
    # 削除する塩基（アンカーの次から length 個）がエクソン内に収まること
    if idx + length >= len(exon.sequence):
        return None
    ref = exon.sequence[idx : idx + length + 1]
    if not set(ref) <= set(BASES):
        return None
    # アンカーと最後の削除塩基が同じだと左にずらせてしまい、正規形にならない
    if ref[0] == ref[-1]:
        return None

    return SyntheticVariant(chrom=exon.chrom, pos=exon.start + idx, ref=ref, alt=ref[0], type="DEL")


MAKERS = {"SNV": _make_snv, "INS": _make_insertion, "DEL": _make_deletion}


def _too_close(a: SyntheticVariant, b: SyntheticVariant, min_distance: int) -> bool:
    # 挿入は pos と pos+1 の間に入るので、どの種類も pos..pos+len(ref) を占有範囲とみなす
    a_start, a_end = a.pos, a.pos + len(a.ref)
    b_start, b_end = b.pos, b.pos + len(b.ref)
    return a.chrom == b.chrom and a_start - b_end < min_distance and b_start - a_end < min_distance


# -----------------------------
# Public API
# -----------------------------


def generate_variants(
    reference: GeneReference, spec: VariantSpec, seed: int
) -> list[SyntheticVariant]:
    """
    リファレンスのエクソン内に架空の変異を作る。同じ reference・spec・seed なら必ず同じ結果になる。
    返す変異は互いに min_distance 以上離れ、ref は必ずリファレンス配列と一致する。
    """
    exons = reference.exons
    total_bp = sum(len(e.sequence) for e in exons)
    if total_bp == 0:
        raise ValueError(f"Reference has no exon sequence: {reference.gene}")

    count = _variant_count(total_bp, spec)
    rng = random.Random(seed)
    variants: list[SyntheticVariant] = []

    for _ in range(count):
        # 種類を先に決めてから位置を引き直す（失敗しやすい種類の割合が下がらないように）
        maker = MAKERS[_pick_type(rng, spec)]
        for _ in range(MAX_ATTEMPTS_PER_VARIANT):
            exon, idx = _pick_position(rng, exons, total_bp)
            variant = maker(rng, spec, exon, idx)
            if variant is None:
                continue
            if any(_too_close(variant, v, spec.min_distance) for v in variants):
                continue
            variants.append(variant)
            break
        else:
            raise ValueError(
                f"Could not place {count} variants in {reference.gene} "
                f"({total_bp}bp, min_distance={spec.min_distance}); placed {len(variants)}"
            )

    return sorted(variants, key=lambda v: v.pos)
