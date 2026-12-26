// Stands in for the agent's service: keeps the calls it gets and lists them on GET.
import { createServer } from "node:http";

const calls: (string | undefined)[] = [];

createServer((request, response) => {
  if (request.method === "POST") calls.push(request.url);
  response.writeHead(request.method === "POST" ? 202 : 200, {
    "Content-Type": "application/json",
  });
  response.end(JSON.stringify(calls));
}).listen(8003, "127.0.0.1");
