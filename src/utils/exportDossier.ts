import { ProphecyReport } from '../types/prophecy';

export function generateMarkdownReport(report: ProphecyReport): string {
  let md = `# PROPHECY ENGINE ACADEMIC RESEARCH DOSSIER
**Evaluation Reference ID:** ${report.id}  
**Date of Evaluation:** ${new Date(report.timestamp).toLocaleDateString()}  
**Inquiry / Claim:** "${report.query}"  
**Disciplinary Domain:** ${report.category}  

---

## 1. EPISTEMOLOGICAL VERDICT & CONFIDENCE GAUGE
- **Verdict Classification:** ${report.verdict.epistemologicalStance}
- **Confidence Rating:** ${report.verdict.confidenceScore}% (${report.verdict.confidenceLabel})
- **Falsifiability Protocol:** ${report.verdict.falsifiabilityStatus}
${report.entityType ? `- **Entity / Classification:** ${report.entityType}\n` : ''}- **Historical Syncretism Trail:** ${report.verdict.syncretismRootSummary}

${report.quickKnowledgeSummary ? `### Knowledge Briefing\n${report.quickKnowledgeSummary}\n\n` : ''}### Executive Synthesis
> "${report.verdict.executiveSummary}"

### Strict Hierarchy Audit
${report.verdict.strictHierarchyAudit}

---

## 2. PHYSICAL MANUSCRIPT & ARTIFACT REPOSITORIES
${(report.physicalManuscriptLocations || [])
  .map(
    (loc) => `* **${loc.manuscriptName}**
  * *Institution:* ${loc.institutionName} (${loc.city}, ${loc.country})
  * *Shelfmark:* ${loc.shelfmark}
  * *Coordinates:* ${loc.latitude}°, ${loc.longitude}°
  * *Access:* ${loc.accessStatus}
  * *Significance:* ${loc.historicalSignificance}
  * *Google Maps:* ${loc.googleMapsUrl}
`
  )
  .join('\n')}

---

## 3. 4-PILLAR CROSS-EVALUATION EVIDENCE

### Pillar I: Academic & Peer-Reviewed Science
- **Confidence Rating:** ${report.pillars.academic.confidenceScore}%
- **Status:** ${report.pillars.academic.evidenceStatus}
- **Stance Synthesis:** ${report.pillars.academic.stanceSummary}
- **Key Findings:**
${report.pillars.academic.keyFindings.map((f) => `  * ${f}`).join('\n')}

**Citations & Excerpts:**
${report.pillars.academic.sources
  .map(
    (s) => `#### ${s.title}
* **Author/Scribe:** ${s.authorOrSource} (${s.yearOrEra})
* **Work:** ${s.work}
* **Hierarchy:** ${s.tierLabel} | Stance: ${s.stance}
${s.manuscriptOrCatalogId ? `* **Catalog / DOI:** ${s.manuscriptOrCatalogId}\n` : ''}
> "${s.primaryExcerpt}"

*Surrounding Context:* ${s.surroundingContext}
`
  )
  .join('\n')}

---

### Pillar II: Historical & Ancient Manuscripts
- **Confidence Rating:** ${report.pillars.historical.confidenceScore}%
- **Status:** ${report.pillars.historical.evidenceStatus}
- **Stance Synthesis:** ${report.pillars.historical.stanceSummary}
- **Key Findings:**
${report.pillars.historical.keyFindings.map((f) => `  * ${f}`).join('\n')}

**Citations & Excerpts:**
${report.pillars.historical.sources
  .map(
    (s) => `#### ${s.title}
* **Author/Scribe:** ${s.authorOrSource} (${s.yearOrEra})
* **Work:** ${s.work}
* **Hierarchy:** ${s.tierLabel} | Stance: ${s.stance}
${s.manuscriptOrCatalogId ? `* **Catalog / DOI:** ${s.manuscriptOrCatalogId}\n` : ''}
> "${s.primaryExcerpt}"

*Surrounding Context:* ${s.surroundingContext}
`
  )
  .join('\n')}

---

### Pillar III: Scriptural & Theological Exegesis
- **Confidence Rating:** ${report.pillars.scriptural.confidenceScore}%
- **Status:** ${report.pillars.scriptural.evidenceStatus}
- **Stance Synthesis:** ${report.pillars.scriptural.stanceSummary}
- **Key Findings:**
${report.pillars.scriptural.keyFindings.map((f) => `  * ${f}`).join('\n')}

**Citations & Excerpts:**
${report.pillars.scriptural.sources
  .map(
    (s) => `#### ${s.title}
* **Author/Scribe:** ${s.authorOrSource} (${s.yearOrEra})
* **Work:** ${s.work}
* **Hierarchy:** ${s.tierLabel} | Stance: ${s.stance}
${s.manuscriptOrCatalogId ? `* **Catalog / DOI:** ${s.manuscriptOrCatalogId}\n` : ''}
> "${s.primaryExcerpt}"

*Surrounding Context:* ${s.surroundingContext}
`
  )
  .join('\n')}

---

### Pillar IV: Esoteric & Occult Traditions
- **Confidence Rating:** ${report.pillars.esoteric.confidenceScore}%
- **Status:** ${report.pillars.esoteric.evidenceStatus}
- **Stance Synthesis:** ${report.pillars.esoteric.stanceSummary}
- **Key Findings:**
${report.pillars.esoteric.keyFindings.map((f) => `  * ${f}`).join('\n')}

**Citations & Excerpts:**
${report.pillars.esoteric.sources
  .map(
    (s) => `#### ${s.title}
* **Author/Scribe:** ${s.authorOrSource} (${s.yearOrEra})
* **Work:** ${s.work}
* **Hierarchy:** ${s.tierLabel} | Stance: ${s.stance}
${s.manuscriptOrCatalogId ? `* **Catalog / DOI:** ${s.manuscriptOrCatalogId}\n` : ''}
> "${s.primaryExcerpt}"

*Surrounding Context:* ${s.surroundingContext}
`
  )
  .join('\n')}

---

## 4. HISTORICAL EVOLUTION TIMELINE
${[...(report.timeline || [])]
  .sort((a, b) => a.eraOrder - b.eraOrder)
  .map(
    (t) => `### ${t.yearOrEra} — ${t.title} (${t.civilizationOrTradition})
* **Key Artifact / Manuscript:** ${t.keyArtifactOrManuscript}
* **Context:** ${t.description}
* **Mutation Vector:** "${t.evolutionVector}"
`
  )
  .join('\n')}

---

## 5. LINGUISTIC ROOTS & ETYMOLOGICAL DRIFT
${report.etymologyAndLinguisticRoots
  .map(
    (e) => `* **${e.rootTerm}** (${e.language})
  * *Literal Meaning:* "${e.literalMeaning}"
  * *Semantic Drift:* ${e.historicalDrift}
`
  )
  .join('\n')}

---

## 6. SCHOLARLY RIGOR & CAVEATS

### Critical Counterarguments
${report.criticalCounterarguments.map((c, i) => `${i + 1}. ${c}`).join('\n')}

### Unresolved Inquiries
${report.openScholarlyQuestions.map((q, i) => `${i + 1}. ${q}`).join('\n')}

---

${
  report.recommendedBooks && report.recommendedBooks.length > 0
    ? `## 7. RECOMMENDED SCHOLARLY REFERENCES & BOOKS
${report.recommendedBooks
  .map(
    (b) => `* **${b.title}** (${b.centuryOrYear})
  * *Author:* ${b.author} [${b.era}]
  * *Key Work:* ${b.keyWork}
  * *Relevance:* ${b.relevanceExplanation}
  ${b.archiveOrSearchUrl ? `* *Archive / Search:* ${b.archiveOrSearchUrl}\n` : ''}`
  )
  .join('\n')}
---
`
    : ''
}*Generated by Prophecy Engine — Scholarly 4-Pillar Cross-Evaluation Platform*
`;
  return md;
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
