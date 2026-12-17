import type { PillarEvaluation, ProphecyReport, SourceCitation } from '../types/prophecy';
import {
  GROUNDING_LEAD,
  GROUNDING_VERIFIED,
  authorityLabel,
  formatConfidence,
  granularityLabel,
  isPreliminaryPillar,
  resolveGroundingTier,
} from './groundingDisplay';
import { sanitizeHttpUrl } from './sanitizeUrl';

function formatGroundedSource(s: SourceCitation): string {
  const tier = resolveGroundingTier(s);
  const authority = authorityLabel(s.tier);
  const gran = granularityLabel(s.contentGranularity);
  const safeUrl = sanitizeHttpUrl(s.onlineSourceUrl) || sanitizeHttpUrl(s.urlOrArchiveRef);

  const lines: string[] = [
    `#### ${s.title}`,
    `* **Author / Source:** ${s.authorOrSource}${s.yearOrEra ? ` (${s.yearOrEra})` : ''}`,
  ];
  if (s.work) lines.push(`* **Work:** ${s.work}`);
  lines.push(
    `* **Source Authority:** ${authority} | **Grounding Status:** ${tier}${gran ? ` (${gran})` : ''}${s.stance ? ` | **Stance:** ${s.stance}` : ''}`
  );
  if (s.manuscriptOrCatalogId) {
    lines.push(`* **Catalog / ID:** ${s.manuscriptOrCatalogId}`);
  }
  if (safeUrl) {
    lines.push(`* **Source URL:** ${safeUrl}`);
  }
  lines.push('');

  if (tier === GROUNDING_VERIFIED) {
    lines.push(`> "${s.primaryExcerpt}"`);
  } else {
    lines.push(`*Summary from retrieved abstract/snippet:* ${s.primaryExcerpt}`);
  }

  if (s.surroundingContext) {
    lines.push('');
    lines.push(`*Context:* ${s.surroundingContext}`);
  }
  lines.push('');
  return lines.join('\n');
}

function formatUnverifiedLead(lead: SourceCitation): string {
  const metaParts = [
    lead.authorOrSource,
    lead.yearOrEra ? `(${lead.yearOrEra})` : '',
    lead.work ? `— ${lead.work}` : '',
  ]
    .filter(Boolean)
    .join(' ');
  const note = lead.primaryExcerpt ? ` — ${lead.primaryExcerpt}` : '';
  return `* **${lead.title}**${metaParts ? ` (${metaParts})` : ''} [Unverified Lead · ${authorityLabel(lead.tier)}]${note}`;
}

function formatPillarSection(heading: string, pillar: PillarEvaluation): string {
  const scoreText = formatConfidence(pillar.confidenceScore);
  const preliminary = isPreliminaryPillar(pillar);

  const groundedSources: SourceCitation[] = [];
  const leads: SourceCitation[] = [];
  const seenLeadIds = new Set<string>();

  for (const s of pillar.sources || []) {
    if (resolveGroundingTier(s) === GROUNDING_LEAD) {
      const k = s.id || `${s.title}-${leads.length}`;
      if (!seenLeadIds.has(k)) {
        seenLeadIds.add(k);
        leads.push(s);
      }
    } else {
      groundedSources.push(s);
    }
  }
  for (const l of pillar.unverifiedLeads || []) {
    const k = l.id || `${l.title}-${leads.length}`;
    if (!seenLeadIds.has(k)) {
      seenLeadIds.add(k);
      leads.push(l);
    }
  }

  const lines: string[] = [
    `### ${heading}`,
    `- **Confidence:** ${scoreText ?? `${pillar.evidenceStatus || 'Insufficient Evidence'} (Unscored)`}${preliminary ? ' [Preliminary — abstract/snippet only]' : ''}`,
    `- **Evidence Status:** ${pillar.evidenceStatus || 'Insufficient Evidence'}`,
    `- **Assessment:** ${pillar.stanceSummary}`,
  ];

  if (pillar.keyFindings && pillar.keyFindings.length > 0) {
    lines.push('- **Key Findings:**');
    for (const f of pillar.keyFindings) {
      lines.push(`  * ${f}`);
    }
  }

  lines.push('');
  if (groundedSources.length > 0) {
    lines.push('**Grounded Sources:**');
    lines.push('');
    for (const s of groundedSources) {
      lines.push(formatGroundedSource(s));
    }
  } else {
    lines.push(
      pillar.evidenceStatus === 'Not Applicable'
        ? '*Not applicable to this lens.*'
        : '*Insufficient evidence: no relevant grounded sources retrieved in this pillar.*'
    );
    lines.push('');
  }

  if (leads.length > 0) {
    lines.push('**Leads to check manually (not retrieved):**');
    for (const lead of leads) {
      lines.push(formatUnverifiedLead(lead));
    }
    lines.push('');
  }

  return lines.join('\n');
}

export function generateMarkdownReport(report: ProphecyReport): string {
  const verdictScore = formatConfidence(report.verdict.confidenceScore);
  const sections: string[] = [];

  // Header & Verdict
  const headerLines: string[] = [
    '# PROPHECY ENGINE RESEARCH DOSSIER',
    `**Evaluation Reference ID:** ${report.id}  `,
    `**Date of Evaluation:** ${new Date(report.timestamp).toLocaleDateString()}  `,
    `**Inquiry / Claim:** ${report.query}  `,
    `**Disciplinary Domain:** ${report.category}  `,
    '',
    '---',
    '',
    '## 1. EPISTEMOLOGICAL VERDICT',
    `- **Verdict Classification:** ${report.verdict.epistemologicalStance}`,
    `- **Confidence:** ${
      verdictScore !== null
        ? `${verdictScore} (${report.verdict.confidenceLabel})`
        : `Unscored (${report.verdict.confidenceLabel || 'Insufficient Evidence'})`
    }`,
    `- **Falsifiability:** ${report.verdict.falsifiabilityStatus}`,
  ];

  if (report.entityType) {
    headerLines.push(`- **Topic Type:** ${report.entityType}`);
  }
  if (report.verdict.syncretismRootSummary) {
    headerLines.push(`- **Historical Syncretism Trail:** ${report.verdict.syncretismRootSummary}`);
  }
  headerLines.push('');

  if (report.quickKnowledgeSummary) {
    headerLines.push('### Knowledge Briefing', report.quickKnowledgeSummary, '');
  }

  headerLines.push('### Executive Synthesis', report.verdict.executiveSummary, '');

  if (report.verdict.strictHierarchyAudit) {
    headerLines.push('### Source Authority Audit', report.verdict.strictHierarchyAudit, '');
  }

  sections.push(headerLines.join('\n'));

  // 4-Pillar Cross-Evaluation (evidence first)
  const pillarsSection = [
    '## 2. 4-PILLAR CROSS-VERIFICATION EVIDENCE',
    '',
    formatPillarSection('Pillar I: Academic & Peer-Reviewed Research', report.pillars.academic),
    '---',
    '',
    formatPillarSection('Pillar II: Historical & Archival Records', report.pillars.historical),
    '---',
    '',
    formatPillarSection('Pillar III: Scriptural & Textual Traditions', report.pillars.scriptural),
    '---',
    '',
    formatPillarSection('Pillar IV: Esoteric, Myth & Folklore', report.pillars.esoteric),
  ].join('\n');
  sections.push(pillarsSection);

  // Optional Physical Manuscript Locations
  const locations = report.physicalManuscriptLocations || [];
  if (locations.length > 0) {
    const locLines = ['## PHYSICAL MANUSCRIPT & ARTIFACT REPOSITORIES', ''];
    for (const loc of locations) {
      const place = [loc.city, loc.country].filter(Boolean).join(', ');
      locLines.push(`* **${loc.manuscriptName}**`);
      locLines.push(`  * *Institution:* ${loc.institutionName}${place ? ` (${place})` : ''}`);
      if (loc.shelfmark) locLines.push(`  * *Shelfmark:* ${loc.shelfmark}`);
      if (
        typeof loc.latitude === 'number' &&
        Number.isFinite(loc.latitude) &&
        typeof loc.longitude === 'number' &&
        Number.isFinite(loc.longitude)
      ) {
        locLines.push(`  * *Coordinates:* ${loc.latitude}°, ${loc.longitude}°`);
      }
      if (loc.accessStatus) locLines.push(`  * *Access:* ${loc.accessStatus}`);
      if (loc.historicalSignificance) {
        locLines.push(`  * *Significance:* ${loc.historicalSignificance}`);
      }
      const safeMapUrl = sanitizeHttpUrl(loc.googleMapsUrl);
      if (safeMapUrl) locLines.push(`  * *Map:* ${safeMapUrl}`);
      const safeScanUrl = sanitizeHttpUrl(loc.digitalScanUrl);
      if (safeScanUrl) locLines.push(`  * *Digital Source:* ${safeScanUrl}`);
      locLines.push('');
    }
    sections.push(locLines.join('\n'));
  }

  // Optional Timeline
  const timeline = report.timeline || [];
  if (timeline.length > 0) {
    const tlLines = ['## HISTORICAL EVOLUTION TIMELINE', ''];
    const sorted = [...timeline].sort((a, b) => a.eraOrder - b.eraOrder);
    for (const t of sorted) {
      tlLines.push(`### ${t.yearOrEra} — ${t.title} (${t.civilizationOrTradition})`);
      if (t.keyArtifactOrManuscript) {
        tlLines.push(`* **Key Record:** ${t.keyArtifactOrManuscript}`);
      }
      tlLines.push(`* **Context:** ${t.description}`);
      if (t.evolutionVector) {
        tlLines.push(`* **Development:** ${t.evolutionVector}`);
      }
      tlLines.push('');
    }
    sections.push(tlLines.join('\n'));
  }

  // Optional Etymology
  const etymology = report.etymologyAndLinguisticRoots || [];
  if (etymology.length > 0) {
    const etyLines = ['## LINGUISTIC ROOTS & SEMANTIC DRIFT', ''];
    for (const e of etymology) {
      etyLines.push(`* **${e.rootTerm}** (${e.language})`);
      if (e.literalMeaning) etyLines.push(`  * *Literal Meaning:* ${e.literalMeaning}`);
      if (e.historicalDrift) etyLines.push(`  * *Semantic Drift:* ${e.historicalDrift}`);
      etyLines.push('');
    }
    sections.push(etyLines.join('\n'));
  }

  // Optional Rigor & Counterarguments
  const counterargs = (report.criticalCounterarguments || []).filter((c) => Boolean(c && c.trim()));
  const openQuestions = (report.openScholarlyQuestions || []).filter((q) => Boolean(q && q.trim()));
  if (counterargs.length > 0 || openQuestions.length > 0) {
    const rigorLines = ['## SCHOLARLY RIGOR & CAVEATS', ''];
    if (counterargs.length > 0) {
      rigorLines.push('### Critical Counterarguments');
      counterargs.forEach((c, i) => rigorLines.push(`${i + 1}. ${c}`));
      rigorLines.push('');
    }
    if (openQuestions.length > 0) {
      rigorLines.push('### Open Scholarly Questions');
      openQuestions.forEach((q, i) => rigorLines.push(`${i + 1}. ${q}`));
      rigorLines.push('');
    }
    sections.push(rigorLines.join('\n'));
  }

  // Optional Recommended Books
  const books = report.recommendedBooks || [];
  if (books.length > 0) {
    const bookLines = ['## SOURCES & FURTHER READING', ''];
    for (const b of books) {
      bookLines.push(`* **${b.title}**${b.centuryOrYear ? ` (${b.centuryOrYear})` : ''}`);
      bookLines.push(`  * *Author:* ${b.author}${b.era ? ` [${b.era}]` : ''}`);
      if (b.keyWork) bookLines.push(`  * *Work:* ${b.keyWork}`);
      if (b.relevanceExplanation) bookLines.push(`  * *Relevance:* ${b.relevanceExplanation}`);
      const safeBookUrl = sanitizeHttpUrl(b.archiveOrSearchUrl);
      if (safeBookUrl) bookLines.push(`  * *Source URL:* ${safeBookUrl}`);
      bookLines.push('');
    }
    sections.push(bookLines.join('\n'));
  }

  sections.push('*Generated by Prophecy Engine — 4-Pillar Cross-Verification Platform*\n');
  return sections.join('\n---\n\n');
}

export function downloadFile(content: string, filename: string, type: string = 'text/markdown'): void {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
