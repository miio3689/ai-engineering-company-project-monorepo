import RfpIntake from "@/components/rfp-intake";

export default function RfpPage() {
  return (
    <main className="mx-auto my-6 grid w-[92%] max-w-4xl min-w-0 gap-6 text-gray-800 sm:my-10">
      <header className="rounded-2xl border border-orange-200 bg-orange-50 p-5 sm:p-8">
        <p className="text-sm font-semibold text-orange-800">Brasaland · Marketing y Experiencia Digital</p>
        <h1 className="mt-2 text-2xl font-bold sm:text-3xl">Recepción de RFPs</h1>
        <p className="mt-2 text-gray-700">
          Sube cada RFP en PDF y se abre un ticket. Un flujo de agentes comprueba que sea una RFP,
          extrae sus datos y reparte el análisis entre Marketing, Operaciones, Procurement y
          Training: al terminar sabrás qué le toca a cada departamento y a quién pedírselo.
        </p>
      </header>
      <RfpIntake />
    </main>
  );
}
