import { createRoot } from "react-dom/client";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import "./index.css";
import { Component } from "./Presentation";
import { DemoStudio } from "./DemoStudio";

createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <Routes>
      <Route path="/studio" element={<DemoStudio />} />
      <Route path="*" element={<Component />} />
    </Routes>
  </BrowserRouter>,
);
