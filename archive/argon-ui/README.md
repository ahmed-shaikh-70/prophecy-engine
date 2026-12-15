# Archived Argon UI Prototype

`prophecy_engine.html` was the standalone single-file HTML prototype for Prophecy Engine. Its unique features have been consolidated into the unified React application (`src/`):

- **Matching Preference Weighting Sliders & Live Verify-Myth Sync** -> `src/components/PreferenceWeightSliders.tsx`
- **Multi-Session Chat History Drawer** -> `src/components/ChatHistoryDrawer.tsx` & `src/components/FollowUpChatEngine.tsx`
- **Linguistic Roots & Semantic Drift Tab** -> `src/components/LinguisticRootsPanel.tsx` backed by `POST /api/v1/linguistic-roots`

All active development now runs through the React + Vite frontend (`npm run dev` on `:5173`) proxying `/api` to the single FastAPI backend (`fastapi_service.main:app` on `:8000`).
