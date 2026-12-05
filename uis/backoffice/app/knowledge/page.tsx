import KnowledgeAssistant from "@/components/knowledge-assistant";

export default function KnowledgePage() {
  return (
    <main className="mx-auto my-4 grid w-[92%] max-w-6xl min-w-0 gap-3 text-gray-800">
      {/* Compact header: the chat below takes the rest of the screen, so its input never falls off-screen. */}
      <header className="rounded-2xl border border-orange-200 bg-orange-50 px-4 py-3 sm:px-5">
        <p className="text-xs font-semibold text-orange-800">Brasaland · Operaciones</p>
        <h1 className="text-xl font-bold sm:text-2xl">Base de conocimiento</h1>
        <p className="hidden text-sm text-gray-700 sm:block">
          Chat en vivo con el asistente de encargados: manuales oficiales, incidencias e inventario. Si se
          desvía, escríbele una corrección y lo interrumpes al momento.
        </p>
      </header>
      <KnowledgeAssistant />
    </main>
  );
}
