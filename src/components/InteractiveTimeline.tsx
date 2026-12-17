import React, { useEffect, useState } from 'react';
import { Clock, History } from 'lucide-react';
import type { TimelineNode } from '../types/prophecy';

export interface InteractiveTimelineProps {
  timeline?: TimelineNode[];
  reportId?: string;
}

export const InteractiveTimeline: React.FC<InteractiveTimelineProps> = ({
  timeline,
  reportId,
}) => {
  const [selectedNodeIndex, setSelectedNodeIndex] = useState<number>(0);

  useEffect(() => {
    setSelectedNodeIndex(0);
  }, [reportId, timeline]);

  if (!timeline || timeline.length === 0) return null;

  const sortedTimeline = [...timeline].sort((a, b) => a.eraOrder - b.eraOrder);
  const activeNode = sortedTimeline[selectedNodeIndex] || sortedTimeline[0];

  return (
    <section
      aria-label="Historical Evolution Timeline"
      className="rounded-xl border border-stone-800 bg-stone-900/60 p-6 space-y-6"
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-stone-800 pb-4">
        <div>
          <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
            <History className="w-5 h-5 text-amber-400" />
            Historical Evolution Timeline
          </h3>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Chronological milestones traced from retrieved sources.
          </p>
        </div>
        <div className="text-xs font-mono text-stone-500 flex items-center gap-1.5">
          <Clock className="w-3.5 h-3.5 text-stone-400" />
          <span>
            {sortedTimeline.length} {sortedTimeline.length === 1 ? 'Epoch' : 'Epochs'}
          </span>
        </div>
      </div>

      {/* Visual Timeline Nodes */}
      <div className="relative pt-3 pb-4">
        <div className="hidden sm:block absolute top-7 left-6 right-6 h-0.5 bg-stone-800" />

        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3 relative z-10">
          {sortedTimeline.map((node, index) => {
            const isSelected = selectedNodeIndex === index;
            return (
              <button
                type="button"
                key={`${node.yearOrEra}-${node.title}-${index}`}
                onClick={() => setSelectedNodeIndex(index)}
                aria-pressed={isSelected}
                className={`p-3 rounded-lg border text-left transition-all group flex flex-col justify-between cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
                  isSelected
                    ? 'bg-amber-950/40 border-amber-500/80 shadow-md ring-1 ring-amber-500/50'
                    : 'bg-stone-950/70 border-stone-800 hover:border-stone-700 hover:bg-stone-800/40'
                }`}
              >
                <div className="flex items-center justify-between w-full mb-1">
                  <span
                    className={`text-[10px] font-mono px-1.5 py-0.2 rounded ${
                      isSelected ? 'bg-amber-500/20 text-amber-300 font-bold' : 'text-stone-500'
                    }`}
                  >
                    {node.yearOrEra}
                  </span>
                  <span
                    className={`w-2 h-2 rounded-full ${
                      isSelected ? 'bg-amber-400' : 'bg-stone-700'
                    }`}
                  />
                </div>
                <h5
                  className={`font-serif text-xs font-bold line-clamp-2 leading-tight ${
                    isSelected ? 'text-amber-200' : 'text-stone-300 group-hover:text-stone-100'
                  }`}
                >
                  {node.title}
                </h5>
                {node.civilizationOrTradition && (
                  <span className="text-[10px] text-stone-500 mt-2 truncate block">
                    {node.civilizationOrTradition}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Selected Node Deep Dive Inspector */}
      {activeNode && (
        <div className="rounded-lg bg-stone-950/80 border border-stone-800 p-5 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-stone-800/80 pb-3">
            <div>
              <div className="flex items-center gap-2 mb-1 flex-wrap">
                <span className="text-xs font-mono font-bold text-amber-400 px-2 py-0.5 rounded bg-amber-950/50 border border-amber-800/60">
                  {activeNode.yearOrEra}
                </span>
                {activeNode.civilizationOrTradition && (
                  <span className="text-xs text-stone-400 font-sans">
                    Context:{' '}
                    <strong className="text-stone-200 font-medium">
                      {activeNode.civilizationOrTradition}
                    </strong>
                  </span>
                )}
              </div>
              <h4 className="font-serif font-bold text-lg text-stone-100">{activeNode.title}</h4>
            </div>

            {activeNode.keyArtifactOrManuscript && (
              <div className="text-xs font-mono text-stone-400 bg-stone-900 px-3 py-1.5 rounded border border-stone-800 shrink-0">
                Key record:{' '}
                <span className="text-stone-300">{activeNode.keyArtifactOrManuscript}</span>
              </div>
            )}
          </div>

          {activeNode.description && (
            <div className="space-y-2">
              <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
                Historical Context
              </span>
              <p className="text-sm text-stone-300 leading-relaxed font-sans">
                {activeNode.description}
              </p>
            </div>
          )}

          {activeNode.evolutionVector && (
            <div className="p-3.5 rounded-lg bg-stone-900/90 border-l-4 border-amber-500 border-stone-800 space-y-1">
              <span className="text-[10px] font-mono uppercase tracking-wider text-amber-400 block font-semibold">
                Development / Shift
              </span>
              <p className="text-sm text-stone-200 leading-relaxed font-sans">
                {activeNode.evolutionVector}
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
