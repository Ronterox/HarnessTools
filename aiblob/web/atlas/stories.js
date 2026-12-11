// Each stage keeps one value in view and links to its producer or consumer.
const ui = 'public/index.html',
  api = 'server.js',
  tests = 'test.js';
const stories = {
  create: {
    name: 'Add a task',
    cue: 'Add',
    mark: '+',
    theme: 'mint',
    words:
      'create insert new form enter write capture submit whitespace blank title api response 201 stored record nextid',
    prompt: 'The app receives a title padded with spaces. What reaches the file?',
    result: 'One new row contains the trimmed title, the next numeric ID and done = false.',
    term: ['nextId', 'The counter stored beside the list. Creating a task consumes its current value.'],
    path: [
      ['Form', '“  Pack camera  ”', 'The browser trims the text before sending it.', ui, 119, 131],
      [
        'POST /api/todos',
        'title → Todo',
        'The API independently trims a string, rejects a blank title and appends the new record.',
        api,
        66,
        78,
      ],
      [
        'save()',
        '{ nextId, todos }',
        'Writes a temporary file and renames it over the saved list.',
        api,
        36,
        39,
      ],
    ],
    run: 'create',
    check: [249, 274],
    scope: 'route-66-2378',
  },
  toggle: {
    name: 'Mark complete',
    cue: 'Pack camera',
    mark: '✓',
    theme: 'lilac',
    words: 'tick finish complete check off toggle patch change done click item status response',
    prompt: 'Someone clicks the title of an active task. What changes after reload?',
    result:
      'The same task ID now has done = true. The server saves the flag before returning the record.',
    term: [
      'idx',
      'The array position found by matching the ID from the URL. The route updates the record at that position.',
    ],
    path: [
      ['List row', 'Task #1', 'Clicking the row sends PATCH with its ID.', ui, 89, 97],
      [
        'Item route',
        'false → true',
        'Only PATCH or DELETE can enter. A missing ID exits before either mutation.',
        api,
        101,
        114,
      ],
      [
        'Stored record',
        'done = true',
        'The changed flag is in the file loaded at startup.',
        api,
        23,
        30,
      ],
    ],
    run: 'toggle',
    check: [321, 343],
  },
  filter: {
    name: 'Filter the list',
    cue: 'Active',
    mark: '≡',
    theme: 'blue',
    words:
      'hide finished focus outstanding pending open work active done hash link tab view cached list',
    prompt: 'The user selects Active. Which tasks reach the renderer, and is there a request?',
    result:
      'The tab shows only unfinished rows from its cached list. Changing the hash makes no HTTP request.',
    term: ['hash', 'The part of this tab’s URL after #. Here it selects all, active or done.'],
    path: [
      [
        'Filter link',
        '#active',
        'A link changes the URL fragment. A hashchange calls refresh.',
        ui,
        48,
        54,
      ],
      ['visible()', 'Todo[] → Todo[]', 'Keeps the rows whose done flag is false.', ui, 36, 46],
      [
        'List',
        'Charge batteries',
        'refresh passes the filtered rows to render. The full cached list still supplies the completed count.',
        ui,
        56,
        70,
      ],
    ],
    check: [276, 319],
    extra: [ui, 133, 134],
  },
  clear: {
    name: 'Clear completed',
    cue: 'Clear completed (1)',
    mark: '−',
    theme: 'peach',
    words:
      'remove finished discard batch delete sweep clean archive completed done bulk purge undo buffer',
    prompt:
      'One finished and one open task share the list. Which one can another client fetch after clearing?',
    result:
      'Only the open task remains on disk. The server retains the removed batch in memory for one undo.',
    term: [
      'lastCleared',
      'The most recent nonempty batch removed by this server. All clients share it.',
    ],
    path: [
      [
        'Clear button',
        '1 finished',
        'The browser counts completed tasks and sends DELETE with done=true.',
        ui,
        72,
        77,
      ],
      [
        'Collection route',
        '2 rows → 1',
        'Partitions the list. A bare DELETE exits with 400.',
        api,
        80,
        89,
      ],
      [
        'Server + file',
        '1 active · 1 held',
        'The active list goes to disk. Only the server keeps the removed row.',
        api,
        33,
        39,
      ],
    ],
    run: 'clear',
    check: [372, 400],
  },
  undo: {
    name: 'Restore the batch',
    cue: 'Undo clear',
    mark: '↶',
    theme: 'lilac',
    words:
      'recover bring back reverse restore undo previously erased removed history lost teammate second client restart sort order',
    prompt: 'Another client adds Bring tripod after the clear. What survives undo?',
    result:
      'All three tasks appear. Undo merges the saved batch with the current list, sorts by numeric ID and empties the buffer.',
    term: [
      'undoCount',
      'This tab’s count for showing the button. The server owns the recoverable records. Reloading the tab resets the count.',
    ],
    path: [
      [
        'Undo button',
        'POST /api/undo-clear',
        'The count controls visibility. The request carries no rows.',
        ui,
        65,
        82,
      ],
      [
        'Server buffer',
        'current + removed',
        'Combines both lists and sorts by id, then consumes the batch.',
        api,
        93,
        99,
      ],
      [
        'Next client',
        'IDs 1, 2, 3',
        'GET returns the merged list. A further undo returns 409.',
        api,
        63,
        65,
      ],
    ],
    run: 'undo',
    check: [540, 551],
  },
};
