import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider, useLocation } from "react-router";
import { AppShell } from "./components/AppShell";
import { Empty } from "./components/ui";
import Actas from "./pages/Actas";
import Asamblea from "./pages/Asamblea";
import Balance from "./pages/Balance";
import Buscar from "./pages/Buscar";
import Comprobantes from "./pages/Comprobantes";
import Comentarios from "./pages/Comentarios";
import ComoFunciona from "./pages/ComoFunciona";
import Diario from "./pages/Diario";
import Gastos from "./pages/Gastos";
import Inicio from "./pages/Inicio";
import Movimientos from "./pages/Movimientos";
import Observaciones from "./pages/Observaciones";
import Pagina from "./pages/Pagina";
import Preguntas from "./pages/Preguntas";
import Reglamento from "./pages/Reglamento";
import Salones from "./pages/Salones";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 5 * 60_000, retry: 1, refetchOnWindowFocus: false } },
});

// The page was called "Análisis": old links (with ?ver=…) still work.
function AnalisisRedirect() {
  const { search, hash } = useLocation();
  return <Navigate to={`/preguntas${search}${hash}`} replace />;
}

const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { path: "/", element: <Inicio /> },
      { path: "/gastos", element: <Gastos /> },
      { path: "/movimientos", element: <Movimientos /> },
      { path: "/comprobantes", element: <Comprobantes /> },
      { path: "/preguntas", element: <Preguntas /> },
      { path: "/analisis", element: <AnalisisRedirect /> },
      { path: "/observaciones", element: <Observaciones /> },
      { path: "/asamblea", element: <Asamblea /> },
      { path: "/balance", element: <Balance /> },
      { path: "/balance/:id", element: <Balance /> },
      { path: "/diario", element: <Diario /> },
      { path: "/salones", element: <Salones /> },
      { path: "/reglamento", element: <Reglamento /> },
      { path: "/reglamento/:id", element: <Reglamento /> },
      { path: "/actas", element: <Actas /> },
      { path: "/actas/:id", element: <Actas /> },
      { path: "/comentarios", element: <Comentarios /> },
      { path: "/buscar", element: <Buscar /> },
      { path: "/paginas/:id", element: <Pagina /> },
      { path: "/como-funciona", element: <ComoFunciona /> },
      { path: "*", element: <Empty>Página no encontrada.</Empty> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
