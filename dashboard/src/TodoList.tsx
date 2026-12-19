import type { Run, TodoStatus } from "./api";
import { usePolling } from "./usePolling";

const TODO_LABELS: Record<TodoStatus, string> = {
  to_do: "To do",
  in_progress: "In progress",
  done: "Done",
  left_for_handler: "Left for a handler",
};

export function TodoList() {
  const { data: run } = usePolling<Run | null>("/api/runs/current");
  if (!run) return null;

  const done = run.todos.filter((t) => t.status === "done").length;
  return (
    <section className="panel">
      <h2>The agent's to-do list</h2>
      <p className="muted">
        Run <span className="mono">{run.run_id}</span>, capped at {run.cap}{" "}
        claims. {done} of {run.todos.length} done
        {run.finished_at ? ", finished." : ", working."}
      </p>
      {run.todos.length === 0 ? (
        <p>The agent is planning its work.</p>
      ) : (
        <ol className="todos">
          {run.todos.map((todo) => (
            <li key={todo.content} className={`todo todo-${todo.status}`}>
              <span className="badge todo-status">
                {TODO_LABELS[todo.status]}
              </span>
              <span className="todo-content">{todo.content}</span>
            </li>
          ))}
        </ol>
      )}
      {run.summary && <p>{run.summary}</p>}
    </section>
  );
}
