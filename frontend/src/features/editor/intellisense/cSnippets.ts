/** Preprocessor directive names and statement snippets (Monaco snippet syntax) for completions. */

export const C_DIRECTIVES: readonly string[] = ["include", "define", "ifdef", "ifndef", "endif", "if", "else", "elif", "undef", "pragma"];

export interface SnippetSpec {
  label: string;
  detail: string;
  body: string;
}

export const C_SNIPPETS: readonly SnippetSpec[] = [
  { label: "for", detail: "for loop", body: "for (${1:int} ${2:i} = 0; $2 < ${3:n}; $2++) {\n\t$0\n}" },
  { label: "while", detail: "while loop", body: "while (${1:condition}) {\n\t$0\n}" },
  { label: "if", detail: "if statement", body: "if (${1:condition}) {\n\t$0\n}" },
  { label: "ifelse", detail: "if / else statement", body: "if (${1:condition}) {\n\t$2\n} else {\n\t$0\n}" },
  {
    label: "switch",
    detail: "switch statement",
    body: "switch (${1:expression}) {\ncase ${2:value}:\n\t$3\n\tbreak;\ndefault:\n\t$0\n\tbreak;\n}",
  },
  { label: "struct", detail: "struct definition", body: "struct ${1:Name} {\n\t$0\n};" },
  { label: "typedef struct", detail: "typedef struct definition", body: "typedef struct ${1:Name} {\n\t$0\n} $1;" },
  { label: "main", detail: "main function", body: "int main(void) {\n\t$0\n\treturn 0;\n}" },
];
