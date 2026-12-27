import { time } from "./api";
import { Diff } from "./Diff";
import type { Recipe } from "./rounds";
import { useHandlerName } from "./session";

export function Recipes({ recipes }: Readonly<{ recipes: Recipe[] }>) {
  const nameOf = useHandlerName();
  return (
    <section className="panel">
      <h2>The improver's recipe</h2>
      <p className="muted">
        The steps the improver follows in each round. A new round uses the
        newest version.
      </p>
      {recipes.map((recipe, index) => (
        <details key={recipe.version} open={index === 0}>
          <summary>
            Version <span className="mono">{recipe.version}</span>
            <span className="muted">
              {recipe.round_id === null
                ? ", by our team"
                : `, from round ${String(recipe.round_id)}`}
              {recipe.approved_by &&
                `, approved by ${nameOf(recipe.approved_by)}`}
              , {time(recipe.created_at)}
            </span>
          </summary>
          <p>{recipe.reason}</p>
          {recipe.changes ? (
            <Diff
              lines={recipe.changes}
              label={`Changes in recipe version ${String(recipe.version)}`}
            />
          ) : (
            <pre className="instructions">{recipe.recipe}</pre>
          )}
        </details>
      ))}
    </section>
  );
}
