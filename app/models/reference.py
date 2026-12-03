from pydantic import BaseModel, Field


class Exon(BaseModel):
    exon_id: str = Field(..., description="Ensembl exon ID, e.g., ENSE00003753508")
    rank: int = Field(..., description="1-based exon number in transcript order")
    chrom: str = Field(..., description="Chromosome name without 'chr', e.g., 17")
    start: int = Field(..., description="1-based inclusive genomic start (forward strand)")
    end: int = Field(..., description="1-based inclusive genomic end (forward strand)")
    sequence: str = Field(..., description="Reference bases on the forward (+) strand")


class GeneReference(BaseModel):
    """
    遺伝子の本物のリファレンス配列（エクソン区間）。
    座標は常にゲノム座標（forward strand）で持ち、cDNA 連結文字列にはしない。
    → 後でイントロンを含める際も取得範囲を広げるだけで済む。
    """

    gene: str = Field(..., description="Gene symbol, e.g., TP53")
    gene_id: str = Field(..., description="Ensembl gene ID")
    transcript_id: str = Field(..., description="Canonical transcript ID with version")
    assembly: str = Field(..., description="Genome assembly, e.g., GRCh38")
    chrom: str = Field(..., description="Chromosome name without 'chr'")
    strand: int = Field(..., description="Gene strand: 1 or -1")
    exons: list[Exon] = Field(..., description="Exons sorted by genomic start")
