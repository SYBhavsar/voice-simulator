import React from 'react';
import { Toaster } from 'react-hot-toast';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import Home from '@/Pages/Home/Index';
import EvalSettings from '@/Pages/EvalSettings/Index';
import EvaluationLogs from '@/Pages/EvaluationLogs/Index';
import Bench from '@/Pages/Simulation/Bench';
import CallLog from '@/Pages/Simulation/CallLog';
import Cases from '@/Pages/Simulation/Cases';
import Compare from '@/Pages/Simulation/Compare';
import Review from '@/Pages/Simulation/Review';
import Run from '@/Pages/Simulation/Run';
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
        {/* The test bench is full screen, with its own header, so it sits outside the Shell. */}
        <Route path="/admin/simulation" element={<Bench />}>
          <Route index element={<Cases />} />
          <Route path="run" element={<Run />} />
          <Route path="review" element={<Review />} />
          <Route path="compare" element={<Compare />} />
          <Route path="calls/:callId" element={<CallLog />} />
        </Route>
        <Route element={<Shell />}>
          <Route path="/admin/home" element={<Home />} />
          <Route path="/admin/voice-evals" element={<VoiceEvalsIndex />} />
          <Route path="/admin/voice-evals/:callId" element={<VoiceEvalsShow />} />
          <Route path="/admin/eval-settings" element={<EvalSettings />} />
          <Route path="/admin/eval-logs" element={<EvaluationLogs />} />
          <Route path="/admin/judge-validation" element={<JudgeValidation />} />
          <Route path="*" element={<Navigate to="/admin/home" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
