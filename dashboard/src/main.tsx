import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";
import { applyTheme, savedTheme } from "./theme";

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");

applyTheme(savedTheme());
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
