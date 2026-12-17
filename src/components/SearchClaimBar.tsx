import React, { useState, useEffect, useId, useRef } from 'react';
import {
  Search,
  Globe,
  Layers,
  ArrowRight,
  RefreshCw,
  X,
  Compass,
  BookOpen,
  Scroll,
  Sparkles,
} from 'lucide-react';
import type {
  ClaimCategory,
  CurrentClaimCategory,
  SearchSuggestion,
} from '../types/prophecy';
import { SEARCH_SUGGESTIONS } from '../data/searchSuggestions';
import { clampText, MAX_QUERY_LEN, MIN_QUERY_LEN } from '../utils/validationLimits';

export interface SearchClaimBarProps {
  onSearch: (query: string, category: ClaimCategory) => void;
  onCrossVerify: (claim: string, category: ClaimCategory) => void;
  isLoadingSearch: boolean;
  isLoadingVerify: boolean;
  selectedCategory: ClaimCategory;
  onSelectCategory: (cat: ClaimCategory) => void;
  /** Optional controlled input value (falls back to internal state when omitted). */
  value?: string;
  onChange?: (val: string) => void;
  /** Incrementing signal that focuses the textarea (e.g. after selecting a landing example chip). */
  focusSignal?: number;
}

export const CLAIM_CATEGORIES: CurrentClaimCategory[] = [
  'All Categories',
  'Science & Technology',
  'History',
  'Religion & Scripture',
  'Mythology & Folklore',
  'Esoteric & Occult',
  'Archaeology',
];

export const SearchClaimBar: React.FC<SearchClaimBarProps> = ({
  onSearch,
  onCrossVerify,
  isLoadingSearch,
  isLoadingVerify,
  selectedCategory,
  onSelectCategory,
  value,
  onChange,
  focusSignal,
}) => {
  const [internalVal, setInternalVal] = useState('');
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const [activeSuggestionIdx, setActiveSuggestionIdx] = useState(-1);
  const searchContainerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const listboxId = useId();
  const minLenHintId = useId();

  const isControlled = value !== undefined;
  const inputVal = isControlled ? value : internalVal;

  const updateInputVal = (next: string) => {
    const clamped = clampText(next, MAX_QUERY_LEN);
    if (!isControlled) {
      setInternalVal(clamped);
    }
    onChange?.(clamped);
  };

  // Focus textarea when an external example chip fills the search box
  useEffect(() => {
    if (focusSignal && focusSignal > 0) {
      setIsDropdownOpen(false);
      setActiveSuggestionIdx(-1);
      textareaRef.current?.focus();
    }
  }, [focusSignal]);

  // Auto-resize textarea smoothly as user types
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

  // Filter neutral general + historical + esoteric suggestions only when text is typed
  const filteredSuggestions = inputVal.trim()
    ? SEARCH_SUGGESTIONS.filter((s) => {
        const q = inputVal.toLowerCase();
        return (
          s.title.toLowerCase().includes(q) ||
          s.subtitle.toLowerCase().includes(q) ||
          s.query.toLowerCase().includes(q) ||
          s.category.toLowerCase().includes(q)
        );
      }).slice(0, 6)
    : [];

  const isListboxOpen = isDropdownOpen && filteredSuggestions.length > 0;
  const trimmedLen = inputVal.trim().length;
  const canSubmit = trimmedLen >= MIN_QUERY_LEN;
  const showMinLengthHint = trimmedLen > 0 && trimmedLen < MIN_QUERY_LEN;
  const isBusy = isLoadingSearch || isLoadingVerify;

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
    if (q.length >= MIN_QUERY_LEN && !isBusy) {
      setIsDropdownOpen(false);
      setActiveSuggestionIdx(-1);
      onSearch(q, selectedCategory);
    }
  };

  const handleRunCrossVerify = () => {
    const q = clampText(inputVal.trim(), MAX_QUERY_LEN);
    if (q.length >= MIN_QUERY_LEN && !isBusy) {
      setIsDropdownOpen(false);
      setActiveSuggestionIdx(-1);
      onCrossVerify(q, selectedCategory);
    }
  };

  /** Selecting a suggestion only fills the input; the user chooses Search or Cross-Verify. */
  const handleSuggestionSelect = (suggestion: SearchSuggestion) => {
    updateInputVal(suggestion.query);
    setIsDropdownOpen(false);
    setActiveSuggestionIdx(-1);
    textareaRef.current?.focus();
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

    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      const highlighted =
        isListboxOpen && activeSuggestionIdx >= 0
          ? filteredSuggestions[activeSuggestionIdx]
          : undefined;
      if (highlighted) {
        handleSuggestionSelect(highlighted);
      } else {
        handleRunSearch();
      }
    }
  };

  const getGroupBadge = (group: SearchSuggestion['group']) => {
    switch (group) {
      case 'general':
        return {
          icon: <BookOpen className="w-3.5 h-3.5 text-sky-400" />,
          label: 'General',
        };
      case 'historical':
        return {
          icon: <Scroll className="w-3.5 h-3.5 text-emerald-400" />,
          label: 'Historical',
        };
      case 'esoteric':
      default:
        return {
          icon: <Sparkles className="w-3.5 h-3.5 text-amber-400" />,
          label: 'Esoteric',
        };
    }
  };

  const activeDescendantId =
    isListboxOpen && activeSuggestionIdx >= 0
      ? `${listboxId}-option-${activeSuggestionIdx}`
      : undefined;

  return (
    <div className="space-y-3" ref={searchContainerRef}>
      {/* Category Filter Row */}
      <div className="flex items-center justify-between flex-wrap gap-2 text-xs">
        <div
          role="group"
          aria-label="Topic category focus"
          className="flex items-center gap-1.5 overflow-x-auto pb-0.5 max-w-full"
        >
          <span className="text-stone-400 font-mono text-[11px] uppercase tracking-wider mr-1 flex items-center gap-1 shrink-0">
            <Compass className="w-3.5 h-3.5 text-amber-400" />
            Category:
          </span>
          {CLAIM_CATEGORIES.map((cat) => (
            <button
              type="button"
              key={cat}
              aria-pressed={selectedCategory === cat}
              onClick={() => onSelectCategory(cat)}
              className={`px-3 py-1 rounded-md font-medium transition-colors whitespace-nowrap text-xs cursor-pointer focus-visible:outline-2 focus-visible:outline-amber-400 ${
                selectedCategory === cat
                  ? 'bg-amber-600 text-stone-100 shadow-sm'
                  : 'bg-stone-900/90 text-stone-400 hover:text-stone-200 border border-stone-800'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      {/* Universal Search & Cross-Verify Input Box */}
      <div className="relative">
        <div className="w-full bg-stone-900 border-2 border-stone-700/90 hover:border-amber-500/60 focus-within:border-amber-500 focus-within:ring-2 focus-within:ring-amber-500/20 rounded-xl shadow-2xl transition-all overflow-hidden flex flex-col">
          {/* Text Input Row */}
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
              aria-label="Ask any question or enter a claim to cross-verify"
              onChange={(e) => {
                updateInputVal(e.target.value);
                setIsDropdownOpen(true);
                setActiveSuggestionIdx(-1);
              }}
              onFocus={() => {
                if (inputVal.trim()) setIsDropdownOpen(true);
              }}
              onKeyDown={handleKeyDown}
              placeholder="Ask any question or enter a claim to investigate (e.g. CRISPR gene editing, Dead Sea Scrolls, Emerald Tablet authorship)..."
              disabled={isBusy}
              className="w-full bg-transparent text-stone-100 placeholder-stone-400 font-sans text-base sm:text-lg focus:outline-none resize-none leading-relaxed min-h-[60px]"
            />

            {inputVal && (
              <button
                type="button"
                onClick={() => {
                  updateInputVal('');
                  setIsDropdownOpen(false);
                  setActiveSuggestionIdx(-1);
                  textareaRef.current?.focus();
                }}
                aria-label="Clear search text"
                className="p-1.5 text-stone-400 hover:text-stone-200 rounded-lg hover:bg-stone-800 transition-colors shrink-0 cursor-pointer"
                title="Clear search text"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          {/* Action Row with Inline Mode Guidance */}
          <div className="px-3.5 sm:px-4.5 py-3 bg-stone-950 border-t border-stone-800/90 space-y-2.5">
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
              {/* Left side: Keyboard shortcut, character count, and single min-length hint */}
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
                {showMinLengthHint && (
                  <>
                    <span className="text-stone-600">·</span>
                    <span
                      id={minLenHintId}
                      role="status"
                      aria-live="polite"
                      className="text-amber-400"
                    >
                      Enter at least {MIN_QUERY_LEN} characters.
                    </span>
                  </>
                )}
              </div>

              {/* Right side: Two clearly differentiated mode buttons with visible inline helper captions */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 shrink-0">
                <div className="flex flex-col gap-1">
                  <button
                    type="button"
                    onClick={handleRunSearch}
                    disabled={isBusy || !canSubmit}
                    aria-describedby={showMinLengthHint ? minLenHintId : undefined}
                    className="w-full px-5 py-2.5 bg-sky-600 hover:bg-sky-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 rounded-lg font-semibold text-xs tracking-wider uppercase transition-all flex items-center justify-center gap-2 shadow-md cursor-pointer disabled:cursor-not-allowed hover:shadow-sky-500/20 focus-visible:outline-2 focus-visible:outline-sky-300"
                  >
                    {isLoadingSearch ? (
                      <>
                        <RefreshCw className="w-4 h-4 animate-spin text-sky-200" />
                        <span>Searching...</span>
                      </>
                    ) : (
                      <>
                        <Globe className="w-4 h-4 text-sky-200" />
                        <span>Search</span>
                      </>
                    )}
                  </button>
                  <span className="text-[11px] text-stone-400 font-sans text-center sm:text-left px-0.5">
                    Any question &middot; cited briefing (&ge;2 sources)
                  </span>
                </div>

                <div className="flex flex-col gap-1">
                  <button
                    type="button"
                    onClick={handleRunCrossVerify}
                    disabled={isBusy || !canSubmit}
                    aria-describedby={showMinLengthHint ? minLenHintId : undefined}
                    className="w-full px-5 py-2.5 bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 rounded-lg font-semibold text-xs tracking-wider uppercase transition-all flex items-center justify-center gap-2 shadow-md cursor-pointer disabled:cursor-not-allowed hover:shadow-amber-500/20 focus-visible:outline-2 focus-visible:outline-amber-300"
                  >
                    {isLoadingVerify ? (
                      <>
                        <RefreshCw className="w-4 h-4 animate-spin text-amber-200" />
                        <span>Cross-Verifying...</span>
                      </>
                    ) : (
                      <>
                        <Layers className="w-4 h-4 text-amber-200" />
                        <span>Cross-Verify</span>
                        <ArrowRight className="w-3.5 h-3.5 text-amber-200 hidden sm:inline" />
                      </>
                    )}
                  </button>
                  <span className="text-[11px] text-stone-400 font-sans text-center sm:text-left px-0.5">
                    Disputed claims &middot; 4-lens source audit
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Autocomplete Dropdown (filling input only) */}
        {isListboxOpen && (
          <div className="absolute top-full left-0 right-0 mt-2 bg-stone-900 border border-stone-700 rounded-xl shadow-2xl z-50 overflow-hidden divide-y divide-stone-800/80 animate-in fade-in duration-150">
            <div className="px-4 py-2 bg-stone-950/90 text-[10px] font-mono uppercase tracking-wider text-stone-400 flex items-center justify-between">
              <span>Suggested Topics ({filteredSuggestions.length})</span>
              <span>↑↓ Navigate · Enter fills input</span>
            </div>

            <div
              id={listboxId}
              role="listbox"
              aria-label="Suggested Topics"
              className="max-h-72 overflow-y-auto"
            >
              {filteredSuggestions.map((suggestion, idx) => {
                const isSelected = idx === activeSuggestionIdx;
                const badge = getGroupBadge(suggestion.group);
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
                    onClick={() => handleSuggestionSelect(suggestion)}
                    className={`w-full px-4 py-3 text-left transition-colors flex items-start gap-3 group cursor-pointer ${
                      isSelected
                        ? 'bg-stone-800/95 ring-1 ring-inset ring-amber-500/50'
                        : 'hover:bg-stone-800/80'
                    }`}
                  >
                    <div className="p-2 rounded-lg bg-stone-950 border border-stone-800 shrink-0 mt-0.5 group-hover:border-amber-500/40">
                      {badge.icon}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span
                          className={`font-serif font-bold text-sm transition-colors truncate ${
                            isSelected ? 'text-amber-300' : 'text-stone-100 group-hover:text-amber-300'
                          }`}
                        >
                          {suggestion.title}
                        </span>
                        <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-stone-950 text-stone-400 border border-stone-800 shrink-0">
                          {suggestion.category}
                        </span>
                      </div>
                      <p className="text-xs text-stone-400 font-sans line-clamp-1 mt-0.5">
                        {suggestion.subtitle}
                      </p>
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
