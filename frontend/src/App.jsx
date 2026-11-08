import React from 'react';
import { Toaster } from 'react-hot-toast';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import EvalSettings from '@/Pages/EvalSettings/Index';
import EvaluationLogs from '@/Pages/EvaluationLogs/Index';
import CompareBuilds from '@/Pages/Simulation/CompareBuilds';
import SimulationCall from '@/Pages/Simulation/CallDetail';
import Simulation from '@/Pages/Simulation/Index';
import JudgeValidation from '@/Pages/JudgeValidation/Index';
import Shell from '@/Pages/Layout/Shell';
import VoiceEvalsIndex from '@/Pages/VoiceEvals/Index';
import VoiceEvalsShow from '@/Pages/VoiceEvals/Show';

// Routes keep the source's /admin paths so links between the ported pages work unchanged.
export default function App() {
  return (
    <BrowserRouter>
      <Toaster position="top-right" />
      <Routes>
        <Route element={<Shell />}>
          <Route path="/admin/voice-evals" element={<VoiceEvalsIndex />} />
          <Route path="/admin/voice-evals/:callId" element={<VoiceEvalsShow />} />
          <Route path="/admin/eval-settings" element={<EvalSettings />} />
          <Route path="/admin/eval-logs" element={<EvaluationLogs />} />
          <Route path="/admin/judge-validation" element={<JudgeValidation />} />
          <Route path="/admin/simulation" element={<Simulation />} />
          <Route path="/admin/simulation/compare" element={<CompareBuilds />} />
          <Route path="/admin/simulation/calls/:callId" element={<SimulationCall />} />
          <Route path="*" element={<Navigate to="/admin/voice-evals" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
