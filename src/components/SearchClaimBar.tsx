import React, { useState, useEffect, useId, useRef } from 'react';
import {
  Search,
  Globe,
  Layers,
  ArrowRight,
  RefreshCw,
  X,
  Compass,
  Sparkles,
  MapPin,
  BookOpen,
  User,
  Flame,
  Scroll,
} from 'lucide-react';
import { ClaimCategory, OccultEntityType, SearchSuggestion } from '../types/prophecy';
import { OCCULT_SEARCH_SUGGESTIONS } from '../data/searchSuggestions';
import { clampText, MAX_QUERY_LEN } from '../utils/validationLimits';

interface SearchClaimBarProps {
  onSearch: (query: string, category: ClaimCategory) => void;
  onCrossVerify: (claim: string, category: ClaimCategory) => void;
  isLoadingSearch: boolean;
  isLoadingVerify: boolean;
  selectedCategory: ClaimCategory;
  onSelectCategory: (cat: ClaimCategory) => void;
}

const CLAIM_CATEGORIES: ClaimCategory[] = [
  'All Categories',
  'Occult History',
  'Scriptural Concept',
  'Ancient Archaeology',
  'Scientific Myth',
  'Metaphysical Claim',
  'Comparative Religion',
];

export const SearchClaimBar: React.FC<SearchClaimBarProps> = ({
  onSearch,
  onCrossVerify,
  isLoadingSearch,
  isLoadingVerify,
  selectedCategory,
  onSelectCategory,
}) => {
  const [inputVal, setInputVal] = useState('');
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const [activeSuggestionIdx, setActiveSuggestionIdx] = useState(-1);
  const searchContainerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const listboxId = useId();
  const crossVerifyHintId = useId();

  // Auto-resize textarea smoothly as user types without any jitter or overlap
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      const scrollHeight = textareaRef.current.scrollHeight;
      textareaRef.current.style.height = `${Math.min(Math.max(scrollHeight, 60), 220)}px`;
    }
  }, [inputVal]);

  // Close dropdown on click outside
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (searchContainerRef.current && !searchContainerRef.current.contains(e.target as Node)) {
        setIsDropdownOpen(false);
        setActiveSuggestionIdx(-1);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Filter suggestions only when there is typed text
  const filteredSuggestions = inputVal.trim()
    ? OCCULT_SEARCH_SUGGESTIONS.filter((s) => {
        const q = inputVal.toLowerCase();
        return (
          s.title.toLowerCase().includes(q) ||
          s.subtitle.toLowerCase().includes(q) ||
          s.query.toLowerCase().includes(q) ||
          s.entityType.toLowerCase().includes(q)
        );
      }).slice(0, 6)
    : [];

  const isListboxOpen = isDropdownOpen && filteredSuggestions.length > 0;
  const trimmedLen = inputVal.trim().length;
  const canSearch = trimmedLen >= 2;
  const canCrossVerify = trimmedLen >= 3;
  const showShortVerifyHint = trimmedLen > 0 && trimmedLen < 3;

  useEffect(() => {
    if (!isListboxOpen) {
      setActiveSuggestionIdx(-1);
    } else if (activeSuggestionIdx >= filteredSuggestions.length) {
      setActiveSuggestionIdx(filteredSuggestions.length - 1);
    }
  }, [isListboxOpen, activeSuggestionIdx, filteredSuggestions.length]);

  useEffect(() => {
    if (isListboxOpen && activeSuggestionIdx >= 0) {
      optionRefs.current[activeSuggestionIdx]?.scrollIntoView?.({ block: 'nearest' });
    }
  }, [isListboxOpen, activeSuggestionIdx]);

  const handleRunSearch = () => {
    const q = clampText(inputVal.trim(), MAX_QUERY_LEN);
    if (q.length >= 2 && !isLoadingSearch && !isLoadingVerify) {
      setIsDropdownOpen(false);
      setActiveSuggestionIdx(-1);
      onSearch(q, selectedCategory);
    }
  };

  const handleRunCrossVerify = () => {
    const q = clampText(inputVal.trim(), MAX_QUERY_LEN);
    if (q.length >= 3 && !isLoadingVerify && !isLoadingSearch) {
      setIsDropdownOpen(false);
      setActiveSuggestionIdx(-1);
      onCrossVerify(q, selectedCategory);
    }
  };

  const handleSuggestionClick = (suggestion: SearchSuggestion) => {
    const clamped = clampText(suggestion.query, MAX_QUERY_LEN);
    setInputVal(clamped);
    setIsDropdownOpen(false);
    setActiveSuggestionIdx(-1);
    onSearch(clamped, suggestion.category);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;

    if (e.key === 'ArrowDown' && filteredSuggestions.length > 0) {
      e.preventDefault();
      if (!isDropdownOpen) {
        setIsDropdownOpen(true);
        setActiveSuggestionIdx(0);
      } else {
        setActiveSuggestionIdx((prev) => (prev + 1) % filteredSuggestions.length);
      }
      return;
    }

    if (e.key === 'ArrowUp' && filteredSuggestions.length > 0) {
      e.preventDefault();
      if (!isDropdownOpen) {
        setIsDropdownOpen(true);
        setActiveSuggestionIdx(filteredSuggestions.length - 1);
      } else {
        setActiveSuggestionIdx((prev) =>
          prev <= 0 ? filteredSuggestions.length - 1 : prev - 1
        );
      }
      return;
    }

    if (e.key === 'Home' && isListboxOpen) {
      e.preventDefault();
      setActiveSuggestionIdx(0);
      return;
    }

    if (e.key === 'End' && isListboxOpen) {
      e.preventDefault();
      setActiveSuggestionIdx(filteredSuggestions.length - 1);
      return;
    }

    if (e.key === 'Escape' && isListboxOpen) {
      e.preventDefault();
      setIsDropdownOpen(false);
      setActiveSuggestionIdx(-1);
      return;
    }

    // Enter without Shift activates highlighted suggestion or runs Search
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      const highlighted =
        isListboxOpen && activeSuggestionIdx >= 0
          ? filteredSuggestions[activeSuggestionIdx]
          : undefined;
      if (highlighted) {
        handleSuggestionClick(highlighted);
      } else {
        handleRunSearch();
      }
    }
  };

  const getEntityIcon = (type: OccultEntityType) => {
    switch (type) {
      case 'Mystical Figure':
        return <User className="w-3.5 h-3.5 text-amber-400" />;
      case 'Occult Process / Ritual':
        return <Flame className="w-3.5 h-3.5 text-rose-400" />;
      case 'Manuscript / Artifact':
        return <Scroll className="w-3.5 h-3.5 text-sky-400" />;
      case 'Entity / Spirit':
        return <Sparkles className="w-3.5 h-3.5 text-purple-400" />;
      case 'Mystical Concept':
      default:
        return <BookOpen className="w-3.5 h-3.5 text-emerald-400" />;
    }
  };

  const activeDescendantId =
    isListboxOpen && activeSuggestionIdx >= 0
      ? `${listboxId}-option-${activeSuggestionIdx}`
      : undefined;

  return (
    <div className="space-y-3" ref={searchContainerRef}>
      {/* Search Engine Header & Domain Selector */}
      <div className="flex items-center justify-between flex-wrap gap-2 text-xs">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 max-w-full">
          <span className="text-stone-400 font-mono text-[11px] uppercase tracking-wider mr-1 flex items-center gap-1 shrink-0">
            <Compass className="w-3.5 h-3.5 text-amber-400" />
            Domain Focus:
          </span>
          {CLAIM_CATEGORIES.map((cat) => (
            <button
              type="button"
              key={cat}
              aria-pressed={selectedCategory === cat}
              onClick={() => onSelectCategory(cat)}
              className={`px-3 py-1 rounded-md font-medium transition-colors whitespace-nowrap text-xs cursor-pointer ${
                selectedCategory === cat
                  ? 'bg-amber-600 text-stone-100 shadow-sm'
                  : 'bg-stone-900/90 text-stone-400 hover:text-stone-200 border border-stone-800'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3 text-[11px] font-mono text-stone-400">
          <span className="flex items-center gap-1 text-sky-400">
            <Globe className="w-3.5 h-3.5" /> Google &amp; Gemini Search
          </span>
          <span>·</span>
          <span className="flex items-center gap-1 text-amber-400">
            <Layers className="w-3.5 h-3.5" /> 4-Pillar Epistemic Verification
          </span>
        </div>
      </div>

      {/* Modern Collision-Free Universal Search Engine Box */}
      <div className="relative">
        <div className="w-full bg-stone-900 border-2 border-stone-700/90 hover:border-amber-500/60 focus-within:border-amber-500 focus-within:ring-2 focus-within:ring-amber-500/20 rounded-xl shadow-2xl transition-all overflow-hidden flex flex-col">
          {/* Text Input Row: Text flows forward completely unobstructed */}
          <div className="p-3.5 sm:p-4.5 flex items-start gap-3 bg-stone-900/95">
            <div className="pt-1.5 text-amber-500 shrink-0">
              <Search className="w-5 h-5" />
            </div>

            <textarea
              ref={textareaRef}
              rows={2}
              value={inputVal}
              maxLength={MAX_QUERY_LEN}
              role="combobox"
              aria-autocomplete="list"
              aria-expanded={isListboxOpen}
              aria-controls={listboxId}
              aria-activedescendant={activeDescendantId}
              aria-label="Search claims, myths, figures, or manuscripts"
              onChange={(e) => {
                setInputVal(clampText(e.target.value, MAX_QUERY_LEN));
                setIsDropdownOpen(true);
                setActiveSuggestionIdx(-1);
              }}
              onFocus={() => {
                if (inputVal.trim()) setIsDropdownOpen(true);
              }}
              onKeyDown={handleKeyDown}
              placeholder="Search any topic, myth, occult concept, figure, ritual, or ask anything (e.g. Tell me more about the baal jin, who was under control of Prophet Sulieman A.s)..."
              disabled={isLoadingSearch || isLoadingVerify}
              className="w-full bg-transparent text-stone-100 placeholder-stone-400 font-sans text-base sm:text-lg focus:outline-none resize-none leading-relaxed min-h-[60px]"
            />

            {inputVal && (
              <button
                type="button"
                onClick={() => {
                  setInputVal('');
                  setIsDropdownOpen(false);
                  setActiveSuggestionIdx(-1);
                }}
                aria-label="Clear search text"
                className="p-1.5 text-stone-400 hover:text-stone-200 rounded-lg hover:bg-stone-800 transition-colors shrink-0 cursor-pointer"
                title="Clear search text"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          {/* Action Row: Separated completely from text input so text NEVER collides with buttons */}
          <div className="px-3.5 sm:px-4.5 py-3 bg-stone-950 border-t border-stone-800/90 flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
            {/* Left side: Character count, validation hint & shortcuts */}
            <div className="flex items-center flex-wrap gap-2 text-[11px] font-mono text-stone-400">
              <span>
                Press{' '}
                <kbd className="px-1.5 py-0.5 rounded bg-stone-800 text-stone-300 border border-stone-700 font-mono">
                  Enter ↵
                </kbd>{' '}
                to Search
              </span>
              <span className="text-stone-600">·</span>
              <span className="text-stone-400">
                {inputVal.length} / {MAX_QUERY_LEN} chars
              </span>
              {showShortVerifyHint && (
                <>
                  <span className="text-stone-600">·</span>
                  <span
                    id={crossVerifyHintId}
                    role="status"
                    aria-live="polite"
                    className="text-amber-400"
                  >
                    {trimmedLen === 2
                      ? 'Cross-Verify requires at least 3 characters (min 3)'
                      : 'Min 2 chars for Search, 3 chars for Cross-Verify'}
                  </span>
                </>
              )}
            </div>

            {/* Right side: Two side-by-side buttons: "Search" and "Cross-Verify" */}
            <div className="flex items-center gap-2.5 shrink-0">
              {/* Button 1: Search (Google Search & Gemini Knowledge Synthesis) */}
              <button
                type="button"
                onClick={handleRunSearch}
                disabled={isLoadingSearch || isLoadingVerify || !canSearch}
                className="flex-1 sm:flex-initial px-5 py-2.5 bg-sky-600 hover:bg-sky-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 rounded-lg font-semibold text-xs tracking-wider uppercase transition-all flex items-center justify-center gap-2 shadow-md cursor-pointer disabled:cursor-not-allowed hover:shadow-sky-500/20"
                title="Search Google web sources, recommended books, and Gemini knowledge briefing"
              >
                {isLoadingSearch ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin text-sky-200" />
                    <span>Searching Google...</span>
                  </>
                ) : (
                  <>
                    <Globe className="w-4 h-4 text-sky-200" />
                    <span>Search</span>
                  </>
                )}
              </button>

              {/* Button 2: Cross-Verify (4-Pillar Epistemic Verification) */}
              <button
                type="button"
                onClick={handleRunCrossVerify}
                disabled={isLoadingVerify || isLoadingSearch || !canCrossVerify}
                aria-describedby={showShortVerifyHint ? crossVerifyHintId : undefined}
                className="flex-1 sm:flex-initial px-5 py-2.5 bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 rounded-lg font-semibold text-xs tracking-wider uppercase transition-all flex items-center justify-center gap-2 shadow-md cursor-pointer disabled:cursor-not-allowed hover:shadow-amber-500/20"
                title="Cross-verify this inquiry across Scriptural, Historical, Academic Science, and Esoteric traditions (minimum 3 characters)"
              >
                {isLoadingVerify ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin text-amber-200" />
                    <span>Auditing 4 Pillars...</span>
                  </>
                ) : (
                  <>
                    <Layers className="w-4 h-4 text-amber-200" />
                    <span>Cross-Verify</span>
                    <ArrowRight className="w-3.5 h-3.5 text-amber-200 hidden sm:inline" />
                  </>
                )}
              </button>
            </div>
          </div>
        </div>

        {/* Real-time Dynamic Autocomplete Dropdown (only shows when user types matching terms) */}
        {isListboxOpen && (
          <div className="absolute top-full left-0 right-0 mt-2 bg-stone-900 border border-stone-700 rounded-xl shadow-2xl z-50 overflow-hidden divide-y divide-stone-800/80 animate-in fade-in duration-150">
            <div className="px-4 py-2 bg-stone-950/90 text-[10px] font-mono uppercase tracking-wider text-stone-400 flex items-center justify-between">
              <span>Matching Research Entities ({filteredSuggestions.length})</span>
              <span>↑↓ Navigate · Enter to select</span>
            </div>

            <div
              id={listboxId}
              role="listbox"
              aria-label="Matching Research Entities"
              className="max-h-72 overflow-y-auto"
            >
              {filteredSuggestions.map((suggestion, idx) => {
                const isSelected = idx === activeSuggestionIdx;
                return (
                  <button
                    ref={(el) => {
                      optionRefs.current[idx] = el;
                    }}
                    id={`${listboxId}-option-${idx}`}
                    key={suggestion.query}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    onMouseEnter={() => setActiveSuggestionIdx(idx)}
                    onClick={() => handleSuggestionClick(suggestion)}
                    className={`w-full px-4 py-3 text-left transition-colors flex items-start gap-3 group cursor-pointer ${
                      isSelected
                        ? 'bg-stone-800/95 ring-1 ring-inset ring-amber-500/50'
                        : 'hover:bg-stone-800/80'
                    }`}
                  >
                    <div className="p-2 rounded-lg bg-stone-950 border border-stone-800 shrink-0 mt-0.5 group-hover:border-amber-500/40">
                      {getEntityIcon(suggestion.entityType)}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={`font-serif font-bold text-sm transition-colors truncate ${
                            isSelected ? 'text-amber-300' : 'text-stone-100 group-hover:text-amber-300'
                          }`}
                        >
                          {suggestion.title}
                        </span>
                        <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-stone-950 text-stone-400 border border-stone-800 shrink-0">
                          {suggestion.entityType}
                        </span>
                      </div>
                      <p className="text-xs text-stone-400 font-sans line-clamp-1 mt-0.5">
                        {suggestion.subtitle}
                      </p>
                      {suggestion.physicalLocationPreview && (
                        <p className="text-[11px] font-mono text-amber-400/80 flex items-center gap-1 mt-1">
                          <MapPin className="w-3 h-3 shrink-0" />
                          <span className="truncate">
                            Held at: {suggestion.physicalLocationPreview}
                          </span>
                        </p>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
