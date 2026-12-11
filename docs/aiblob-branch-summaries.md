# Function and branch summaries

[Browse server.js](http://127.0.0.1:8798/server-branches.html) or [start with Create todo](http://127.0.0.1:8798/server-branches.html#route-66-2378). The generated [standalone HTML](../aiblob/web/server-branches.html) also opens directly from disk. The input is the simple API in `test-webapp/server.js`. The file outline contains 49 scopes.

| Scope | Count |
|---|---:|
| Module | 1 |
| Functions, named helpers and anonymous callbacks | 16 |
| HTTP route branches | 7 |
| Other `if` branches | 11 |
| Conditional expressions | 4 |
| Try bodies and catch handlers | 10 |

Each selection shows the signature, variables and numbered operations. The source disclosure gives the original text and line numbers. Selecting a linked call such as `save()` opens its implementation. Function definitions and registered callbacks have their own scopes. A guard that fits on one line keeps its exit beside the condition. Short-circuit expressions stay together so the reader can see which operands are conditional.

## What the types mean

In Create todo, `body → { title?: string }` describes the field the branch checks. `JSON.parse` also accepts other JSON values at runtime. The parser obtains ordinary JavaScript and Node types from the TypeScript language service, then adds local evidence for checked properties, object construction, array elements and arguments at visible call sites. These inferences describe observed use in the input file. Dynamic writes and external callers can supply other shapes.

`Todo` is a display name derived from the local object named `todo`. The element name in `Todo[]` comes from the object passed to `todos.push`. Similarly, `rawBody` names the intermediate result of `await readBody(req)`. The helper resolves a string. In the original source that expression is nested directly inside `JSON.parse`. The summary introduces the name so readers can follow the value through both calls.

A shared predicate can be factored into one route signature. A disjunction of complete routes preserves each method/path pair. The item route in this file displays its actual path regular expression, including the capture. A guard the route formatter cannot interpret stays in JavaScript. Comments such as “Create todo” are inferred display titles.

## Regenerate

From the HarnessTools root, use the following commands. The generator accepts another JavaScript input path and output HTML path. It analyzes source without executing the inspected application.

```sh
npm ci --prefix aiblob/branch-summary
node aiblob/branch-summary/cli.mjs test-webapp/server.js aiblob/web/server-branches.html
node --test aiblob/branch-summary/summary.test.mjs
```

## Parser research

Tree-sitter exposes named syntax nodes, child fields and source positions. Those are sufficient for locating a condition, its body and nested functions. The branch format also needs to know whether two uses of `body` refer to the same declaration and what type a particular expression has. TypeScript provides those queries through its checker. For this JavaScript implementation, using the language service in-process lets one syntax tree supply both sets of information. [Tree-sitter parsing guide](https://tree-sitter.github.io/tree-sitter/using-parsers/2-basic-parsing.html) · [TypeScript compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API#using-the-type-checker)

JavaScript permits open-ended objects, and an empty array can start out as `any[]`. TypeScript also tracks guards and assignments through control flow. This explains a practical difference in this example: displaying the initial type of `todos = []` alone loses the relationship to the record that the POST branch appends. The generated summary adds that relationship and keeps the original source available. [Checking JavaScript files](https://www.typescriptlang.org/docs/handbook/type-checking-javascript-files.html) · [Control-flow narrowing](https://www.typescriptlang.org/docs/handbook/2/narrowing.html#control-flow-analysis)
