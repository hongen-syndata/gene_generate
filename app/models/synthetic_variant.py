from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SyntheticVariant(BaseModel):
    """
    アプリが作った架空の変異。VCF と同じ表現で持つ。
    挿入・削除は直前の 1 塩基（アンカー）を ref/alt の先頭に含める（VCF の決まり）。
    例: 削除 ref="ACT", alt="A" / 挿入 ref="A", alt="AGG"
    """

    chrom: str = Field(..., description="Chromosome name without 'chr', e.g., 17")
    pos: int = Field(..., description="1-based GRCh38 position of the first base of ref")
    ref: str = Field(..., description="Reference bases (forward strand), VCF style")
    alt: str = Field(..., description="Alternate bases (forward strand), VCF style")
    type: Literal["SNV", "INS", "DEL"] = Field(..., description="Variant type")


class VariantSpec(BaseModel):
    """
    変異の作り方。初期値は遺伝性（生殖細胞系列）変異のおおよその実態に合わせている。
    - 密度: エクソン内でおよそ 1,500bp に 1 か所
    - 種類: エクソン内の実態は置換が 95% 以上だが、テストで indel の処理を
      確かめられるよう indel を多めにしている
    - 置換: 転位（A<->G, C<->T）が転換の約 2 倍
    - indel 長: 1bp が約半分、長いほど少ない（幾何分布）
    """

    count: int | None = Field(
        None, ge=1, description="Number of variants. If None, derived from bp_per_variant"
    )
    bp_per_variant: int = Field(1500, ge=1, description="Exonic bp per variant when count is None")
    snv_ratio: float = Field(0.90, ge=0, le=1, description="Fraction of SNVs")
    ins_ratio: float = Field(0.05, ge=0, le=1, description="Fraction of insertions")
    del_ratio: float = Field(0.05, ge=0, le=1, description="Fraction of deletions")
    ti_tv_ratio: float = Field(2.0, gt=0, description="Transition / transversion ratio for SNVs")
    indel_length_p: float = Field(
        0.5, gt=0, le=1, description="Geometric p for indel length (P(len=1) is about p)"
    )
    max_indel_length: int = Field(10, ge=1, description="Maximum indel length in bp")
    min_distance: int = Field(
        10, ge=1, description="Minimum bp between variants so they never overlap or interact"
    )

    @model_validator(mode="after")
    def _ratios_sum_to_one(self):
        total = self.snv_ratio + self.ins_ratio + self.del_ratio
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"snv/ins/del ratios must sum to 1, got {total}")
        return self
