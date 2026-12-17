import type { CurrentClaimCategory, SearchSuggestion } from '../types/prophecy';

export const SEARCH_SUGGESTIONS: SearchSuggestion[] = [
  // General & Science
  {
    title: 'CRISPR-Cas9 Gene Editing',
    group: 'general',
    category: 'Science & Technology',
    subtitle: 'Mechanism, bacterial immune origins, and peer-reviewed clinical milestones',
    query: 'How does CRISPR-Cas9 gene editing work and what are its current clinical applications?',
  },
  {
    title: 'mRNA Vaccine Delivery & Immune Response',
    group: 'general',
    category: 'Science & Technology',
    subtitle: 'Lipid nanoparticle delivery, translation kinetics, and published safety data',
    query: 'How do mRNA vaccines trigger immunity and how was lipid nanoparticle delivery developed?',
  },
  {
    title: 'James Webb Space Telescope Deep-Field Findings',
    group: 'general',
    category: 'Science & Technology',
    subtitle: 'Infrared spectroscopy of early galaxies and exoplanet atmospheres',
    query: 'What have James Webb Space Telescope observations revealed about early galaxy formation?',
  },
  {
    title: 'Geomagnetic Storms & Auroras',
    group: 'general',
    category: 'Science & Technology',
    subtitle: 'Coronal mass ejections, magnetosphere coupling, and atmospheric emission spectra',
    query: 'What causes geomagnetic storms and auroras in Earth upper atmosphere?',
  },
  // Historical & Archaeological
  {
    title: 'Dead Sea Scrolls (Qumran)',
    group: 'historical',
    category: 'Archaeology',
    subtitle: 'Radiocarbon dating, Second Temple textual variants, and paleographic analysis',
    query: 'What are the Dead Sea Scrolls and how have scholars dated and analyzed them?',
  },
  {
    title: 'Library of Alexandria Destruction Accounts',
    group: 'historical',
    category: 'History',
    subtitle: 'Comparing classical accounts of Caesar, Aurelian, and late-antique decline',
    query: 'Did the Library of Alexandria burn down in a single fire or decline over centuries?',
  },
  {
    title: 'Silk Road Trade & Cultural Exchange',
    group: 'historical',
    category: 'History',
    subtitle: 'Overland routes connecting Han China, Central Asia, Persia, and the Mediterranean',
    query: 'How did Silk Road trade routes connect Han China, Central Asia, and the Roman world?',
  },
  {
    title: 'Gobekli Tepe & Pre-Pottery Neolithic Sites',
    group: 'historical',
    category: 'Archaeology',
    subtitle: 'Excavation stratigraphy, radiocarbon chronology, and scholarly debates on purpose',
    query: 'What does archaeological evidence show about Gobekli Tepe and its builders?',
  },
  {
    title: 'Antikythera Mechanism',
    group: 'historical',
    category: 'Archaeology',
    subtitle: 'Hellenistic bronze geared astronomical calculator recovered from a Greek shipwreck',
    query: 'How did the Antikythera mechanism calculate eclipses and planetary cycles?',
  },
  // Scriptural, Comparative Religion & Esoteric
  {
    title: 'Hermes Trismegistus & the Emerald Tablet',
    group: 'esoteric',
    category: 'Esoteric & Occult',
    subtitle: 'Arabic Sirr al-Khaliqa transmission, Latin translations, and Hellenistic Hermetica',
    query: 'Did Hermes Trismegistus actually write the Emerald Tablet?',
  },
  {
    title: 'Jinn in Scripture & Scholarship',
    group: 'esoteric',
    category: 'Religion & Scripture',
    subtitle: 'Qur’anic passages, pre-Islamic Arabian poetry, and comparative Near Eastern studies',
    query: 'What do scripture and modern scholarship say about jinn in the Quran?',
  },
  {
    title: 'Epic of Gilgamesh & Ancient Flood Narratives',
    group: 'historical',
    category: 'Mythology & Folklore',
    subtitle: 'Comparison of Atrahasis, Tablet XI of Gilgamesh, and Genesis flood accounts',
    query: 'How does the flood narrative in the Epic of Gilgamesh compare with Genesis?',
  },
  {
    title: 'Voynich Manuscript Authorship & Cipher Debates',
    group: 'esoteric',
    category: 'History',
    subtitle: '15th-century vellum radiocarbon dating, statistical linguistics, and cipher hypotheses',
    query: 'Is the Voynich Manuscript an undeciphered language, a cipher, or a medieval hoax?',
  },
  {
    title: 'John Dee & Renaissance Enochian Notebooks',
    group: 'esoteric',
    category: 'Esoteric & Occult',
    subtitle: 'Elizabethan natural philosophy, archival diaries, and linguistic analyses of Enochian',
    query: 'What do historical archives show about John Dee and Edward Kelley Enochian sessions?',
  },
  {
    title: 'Ugaritic Baal Cycle & Levantine Religion',
    group: 'historical',
    category: 'Religion & Scripture',
    subtitle: 'Late Bronze Age Ras Shamra tablets and comparative Northwest Semitic philology',
    query: 'What do the Ugaritic Baal Cycle tablets reveal about Bronze Age Levantine religion?',
  },
];

export interface LandingExampleChip {
  label: string;
  query: string;
  category: CurrentClaimCategory;
}

export const LANDING_GENERAL_EXAMPLES: LandingExampleChip[] = [
  {
    label: 'CRISPR gene editing',
    query: 'How does CRISPR-Cas9 gene editing work?',
    category: 'Science & Technology',
  },
  {
    label: 'Dead Sea Scrolls dating',
    query: 'What are the Dead Sea Scrolls and how were they dated?',
    category: 'Archaeology',
  },
  {
    label: 'Antikythera mechanism',
    query: 'How did the Antikythera mechanism calculate astronomical cycles?',
    category: 'History',
  },
  {
    label: 'Geomagnetic storms & auroras',
    query: 'What causes geomagnetic storms and auroras in Earth upper atmosphere?',
    category: 'Science & Technology',
  },
];

export const LANDING_CROSS_VERIFY_EXAMPLES: LandingExampleChip[] = [
  {
    label: 'Emerald Tablet authorship',
    query: 'Did Hermes Trismegistus actually write the Emerald Tablet?',
    category: 'Esoteric & Occult',
  },
  {
    label: 'Jinn in scripture & scholarship',
    query: 'What do scripture and modern scholarship say about jinn in the Quran?',
    category: 'Religion & Scripture',
  },
  {
    label: 'Library of Alexandria fire',
    query: 'Did the Library of Alexandria burn down in a single fire?',
    category: 'History',
  },
  {
    label: 'Voynich Manuscript cipher',
    query: 'Is the Voynich Manuscript an undeciphered language or a medieval hoax?',
    category: 'Esoteric & Occult',
  },
];
