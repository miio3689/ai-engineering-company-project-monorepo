import KnowledgeAssistant from "@/components/knowledge-assistant";
import T from "@/components/t";

export default function KnowledgePage() {
  return (
    <main className="mx-auto my-4 grid w-[92%] max-w-6xl min-w-0 gap-3 text-gray-800">
      {/* Compact header: the chat below takes the rest of the screen, so its input never falls off-screen. */}
      <header className="rounded-2xl border border-orange-200 bg-orange-50 px-4 py-3 sm:px-5">
        <p className="text-xs font-semibold text-orange-800"><T k="pages.eyebrowOperations" /></p>
        <h1 className="text-xl font-bold sm:text-2xl"><T k="pages.knowledge.title" /></h1>
        <p className="hidden text-sm text-gray-700 sm:block"><T k="pages.knowledge.intro" /></p>
      </header>
      <KnowledgeAssistant />
    </main>
  );
}
