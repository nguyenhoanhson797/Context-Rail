/** "1 warning", "2 warnings": the count and its noun agree everywhere. */
export const plural = (count: number, one: string, many = `${one}s`): string =>
  `${count} ${count === 1 ? one : many}`;
