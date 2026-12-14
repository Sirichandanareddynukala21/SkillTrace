import { useQuery } from "@tanstack/react-query";
import { api, errorMessage, type Health } from "../api/client";

const SERVICE_NAMES: Record<string, string> = {
  db: "Database (PostgreSQL)",
  disk: "Disk space",
  chroma: "Vector store (ChromaDB)",
  embeddings: "Embedding model",
  llm_gemini: "Gemini (primary AI model)",
  llm_ollama: "Ollama (local fallback model)",
};

export function SystemHealth() {
  const { data, error } = useQuery({
    queryKey: ["health"],
    queryFn: async () => (await api.get<Health>("/health")).data,
    refetchInterval: 5000,
  });

  return (
    <>
      <h1 className="text-2xl font-bold">System health</h1>
      {error && (
        <p role="alert" className="mt-6 text-redpen">
          {errorMessage(error)}
        </p>
      )}
      {!data && !error && <p className="mt-6 text-pencil">Checking services…</p>}
      {data && (
        <table className="mt-6 w-full text-left">
          <thead>
            <tr className="border-b border-rule text-pencil">
              <th className="py-2 font-normal">Service</th>
              <th className="py-2 font-normal">Status</th>
              <th className="py-2 font-normal">Details</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data).map(([name, { status, detail }]) => (
              <tr key={name} className="border-b border-rule">
                <td className="py-3">{SERVICE_NAMES[name] ?? name}</td>
                <td className={`py-3 font-bold ${status === "ok" ? "text-verified" : "text-redpen"}`}>
                  {status === "ok" ? "Running" : "Down"}
                </td>
                <td className="py-3">{detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
