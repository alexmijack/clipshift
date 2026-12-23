import "./csrf"; // first: the API token on every write request (1.2.52)
import { installKeyGuard } from "./keyguard";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { AppStateProvider } from "./appstate";
import { I18nProvider } from "./i18n";
import { JobsProvider } from "./jobs";
import { LanGate } from "./components/LanAccess";
import { MetaProvider } from "./meta";
import { ToastProvider } from "./toast";
import { UiModeProvider } from "./uimode";
import { initPersonal } from "./personalize";
import "./fonts.css";
import "./themes.css";
import "./styles.css";
import "./easy.css";
// the share board (Easy project, Share clips, Library cards): global, as before 1.2.81 (it came with the
// top bar's uploads pill, which is gone)
import "./share.css";
import "./ui2.css"; // 1.2.112: glass, springs, view transitions
import "./big.css"; // 1.2.119: Easy mode, only under html[data-big] (last)

initPersonal(); // 1.2.69: the theme (index.html already painted it from storage)
installKeyGuard(); // 1.2.59: before any other key listener

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <I18nProvider>
      <LanGate>
        <MetaProvider>
          <ToastProvider>
            <JobsProvider>
              <AppStateProvider>
                <UiModeProvider>
                  <App />
                </UiModeProvider>
              </AppStateProvider>
            </JobsProvider>
          </ToastProvider>
        </MetaProvider>
      </LanGate>
    </I18nProvider>
  </StrictMode>,
);
