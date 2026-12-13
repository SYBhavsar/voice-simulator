import React from 'react';
import { Toaster } from 'react-hot-toast';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import Bench from '@/Pages/Simulation/Bench';
import CallView from '@/Pages/Simulation/CallView';
import Cases from '@/Pages/Simulation/Cases';
import Run from '@/Pages/Simulation/Run';

export default function App() {
  return (
    <BrowserRouter>
      <Toaster position="top-right" />
      <Routes>
        <Route path="/admin/simulation" element={<Bench />}>
          <Route index element={<Cases />} />
          <Route path="run" element={<Run />} />
          <Route path="calls/:callId" element={<CallView />} />
        </Route>
        <Route path="*" element={<Navigate to="/admin/simulation" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
