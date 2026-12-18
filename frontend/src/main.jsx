import { createRoot } from "react-dom/client";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/kit.css";
import "./styles/studio.css";
import { ToastProvider } from "./components/ui.jsx";
import { I18nProvider } from "./i18n.jsx";
import AppShell from "./shell/AppShell.jsx";
import { LoginGate } from "./shell/Login.jsx";

createRoot(document.getElementById("root")).render(
  <I18nProvider>
    <ToastProvider>
      <LoginGate><AppShell /></LoginGate>
    </ToastProvider>
  </I18nProvider>,
);
