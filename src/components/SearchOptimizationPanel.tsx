import React from 'react';
import {
  Cpu,
  Filter,
  GitMerge,
  Maximize2,
  BookOpen,
  Scroll,
  Sparkles,
  Microscope,
} from 'lucide-react';
import { DomainQueryExpansion, SearchOptimizationTelemetry } from '../types/prophecy';

interface SearchOptimizationPanelProps {
  query: string;
  domainExpansion?: DomainQueryExpansion;
  telemetry?: SearchOptimizationTelemetry;
}

export const SearchOptimizationPanel: React.FC<SearchOptimizationPanelProps> = ({
  query,
  domainExpansion,
  telemetry,
}) => {
  const qLower = query.toLowerCase();
  const isJinnOrBaal =
    qLower.includes('jinn') ||
    qLower.includes('jin') ||
    qLower.includes('baal') ||
    qLower.includes('sulaiman') ||
    qLower.includes('solomon');

  const expansion: DomainQueryExpansion = domainExpansion || {
    academicVector: isJinnOrBaal
      ? 'pre-Islamic Arabian animism anthropology Levantine storm-deity epigraphy combustion plasma physics'
      : `${query} archaeological stratigraphy cognitive anthropology philological historiography`,
    scripturalVector: isJinnOrBaal
      ? 'Arabic triliteral root j-n-n (ج-ن-ن) Strong\'s H1168 (Ba\'al) Surah 15:27 Surah 34:12-14 1 Kings 18'
      : `${query} Semitic triliteral root Strong's Concordance Septuagint canonical exegesis`,
    manuscriptVector: isJinnOrBaal
      ? 'Utukku Lemnutu British Museum BM 38283 Ras Shamra KTU 1.1-1.6 Testament of Solomon Sloane MS'
      : `${query} Enuma Elish Dead Sea Scrolls British Museum cuneiform shelfmark codex`,
    esotericVector: isJinnOrBaal
      ? 'Stith Thompson Motif Index F400 (Spirits) D2177 (Binding spirits) Ars Goetia Khatam Sulayman'
      : `${query} Stith Thompson Motif Index A1010 (Deluge) F400 Hermetic grimoire motif`,
    academicTerms: isJinnOrBaal
      ? [
          'pre-Islamic Arabian animism anthropology',
          'combustion plasma physics (smokeless fire)',
          'Levantine Bronze Age epigraphy',
        ]
      : [
          'archaeological paleography & stratigraphy',
          'cognitive anthropology of religion',
          'comparative Near Eastern philology',
        ],
    scripturalRootsAndStrongNumbers: isJinnOrBaal
      ? [
          'Arabic root j-n-n (ج-ن-ن · to conceal)',
          "Hebrew Strong's H1168 (Ba'al · בַּעַל)",
          'Surah Al-Hijr 15:27 & Surah Saba 34:12-14',
        ]
      : [
          'Triliteral Semitic root morphology',
          "Strong's Hebrew/Greek Concordance IDs",
          'Canonical chapter:verse cross-references',
        ],
    manuscriptArtifactsAndShelfmarks: isJinnOrBaal
      ? [
          'British Museum BM 38283 (Utukku Lemnutu)',
          'Ras Shamra Cuneiform KTU 1.1–1.6',
          'British Library Sloane MS 3847',
        ]
      : [
          'Enuma Elish & Gilgamesh Tablet XI',
          'Dead Sea Scrolls (Qumran Cave 4)',
          'British Museum K.3375 / BM 38283',
        ],
    esotericMotifIndexCodes: isJinnOrBaal
      ? [
          'Stith Thompson Motif F400 (Spirits & Demons)',
          'Motif D2177 (Alchemical/Magical Confinement)',
          'Motif D1421 (Summoning by Signet Ring)',
        ]
      : [
          'Stith Thompson Motif A1010 (Deluge)',
          'Motif F400 (Supernatural Beings)',
          'Motif D1273 (Magical Formulae & Seals)',
        ],
  };

  const stats: SearchOptimizationTelemetry = telemetry || {
    hybridCandidatesFetched: 0,
    bm25SparseWeight: 0.45,
    denseVectorWeight: 0.55,
    crossEncoderModel: null,
    noiseDiscardPercentage: null,
    survivingPrecisionChunks: 0,
    contextWindowRadiusParagraphs: 0,
  };

  return (
    <section className="rounded-xl border border-stone-800 bg-stone-900/75 p-5 sm:p-6 space-y-5 shadow-xl">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 border-b border-stone-800 pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="px-2 py-0.5 rounded bg-emerald-950/70 border border-emerald-700/50 text-[10px] font-mono uppercase tracking-widest text-emerald-300 flex items-center gap-1.5">
              <Cpu className="w-3 h-3 text-emerald-400" />
              4-Stage Retrieval &amp; Precision Architecture
            </span>
            <span className="text-[11px] font-mono text-stone-400">
              Cross-Linguistic Expansion · Hybrid BM25+Vector · Reranker · ±{stats.contextWindowRadiusParagraphs} Para Window
            </span>
          </div>
          <h3 className="font-serif font-bold text-lg text-stone-100">
            Search Engine Precision &amp; Anti-Noise Telemetry
          </h3>
        </div>

        {/* Honest Pipeline Telemetry Badges */}
        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
          <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-stone-800 text-sky-300 flex items-center gap-1.5">
            <GitMerge className="w-3.5 h-3.5 text-sky-400" />
            Candidates Fetched: {stats.hybridCandidatesFetched} · BM25 ({Math.round(stats.bm25SparseWeight * 100)}%) + Dense ({Math.round(stats.denseVectorWeight * 100)}%)
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-emerald-800/60 text-emerald-300 flex items-center gap-1.5">
            <Filter className="w-3.5 h-3.5 text-emerald-400" />
            Reranker: {stats.crossEncoderModel ?? 'None (Unscored)'} · Noise Discarded:{' '}
            {stats.noiseDiscardPercentage != null ? `${stats.noiseDiscardPercentage}%` : 'N/A'}
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-amber-800/60 text-amber-300 flex items-center gap-1.5">
            <Maximize2 className="w-3.5 h-3.5 text-amber-400" />
            Context Window: ±{stats.contextWindowRadiusParagraphs} Paragraphs
          </span>
        </div>
      </div>

      {/* 1. Domain-Specific Query Expansion (Cross-Linguistic Vocabulary Mapping) */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3.5">
        {/* Academic Vector */}
        <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
          <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-sky-400 font-semibold">
            <Microscope className="w-3.5 h-3.5" />
            1. Academic Vocabulary
          </div>
          <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
            {expansion.academicVector}
          </p>
          <div className="flex flex-wrap gap-1 pt-1">
            {expansion.academicTerms.map((term, i) => (
              <span
                key={i}
                className="text-[10px] font-mono px-2 py-0.5 rounded bg-sky-950/40 border border-sky-800/40 text-sky-200"
              >
                {term}
              </span>
            ))}
          </div>
        </div>

        {/* Scriptural Roots & Strong's Concordance */}
        <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
          <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-emerald-400 font-semibold">
            <BookOpen className="w-3.5 h-3.5" />
            2. Scriptural Roots & Strong's
          </div>
          <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
            {expansion.scripturalVector}
          </p>
          <div className="flex flex-wrap gap-1 pt-1">
            {expansion.scripturalRootsAndStrongNumbers.map((term, i) => (
              <span
                key={i}
                className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-950/40 border border-emerald-800/40 text-emerald-200"
              >
                {term}
              </span>
            ))}
          </div>
        </div>

        {/* Manuscript Codices & Shelfmarks */}
        <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
          <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-amber-400 font-semibold">
            <Scroll className="w-3.5 h-3.5" />
            3. Manuscript Shelfmarks
          </div>
          <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
            {expansion.manuscriptVector}
          </p>
          <div className="flex flex-wrap gap-1 pt-1">
            {expansion.manuscriptArtifactsAndShelfmarks.map((term, i) => (
              <span
                key={i}
                className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-950/40 border border-amber-800/40 text-amber-200"
              >
                {term}
              </span>
            ))}
          </div>
        </div>

        {/* Esoteric / Folklore Motif Index */}
        <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
          <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-purple-400 font-semibold">
            <Sparkles className="w-3.5 h-3.5" />
            4. Folklore Motif Index
          </div>
          <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
            {expansion.esotericVector}
          </p>
          <div className="flex flex-wrap gap-1 pt-1">
            {expansion.esotericMotifIndexCodes.map((term, i) => (
              <span
                key={i}
                className="text-[10px] font-mono px-2 py-0.5 rounded bg-purple-950/40 border border-purple-800/40 text-purple-200"
              >
                {term}
              </span>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
};
