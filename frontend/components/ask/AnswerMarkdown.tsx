import { answerBlocks, type Span } from "@/lib/answer";
import { cn } from "@/lib/utils";

/** An answer's short Markdown (paragraphs, lists, bold) rendered as text, never as HTML. */
export function AnswerMarkdown({ text, className }: { text: string; className?: string }) {
  return (
    <div className={cn("space-y-2.5", className)}>
      {answerBlocks(text).map((block, index) => {
        if (block.kind === "paragraph") {
          return (
            <p key={index}>
              {block.lines.map((line, lineIndex) => (
                <span key={lineIndex}>
                  {lineIndex > 0 && <br />}
                  <Spans spans={line} />
                </span>
              ))}
            </p>
          );
        }
        const List = block.ordered ? "ol" : "ul";
        return (
          <List
            key={index}
            start={block.ordered ? block.start : undefined}
            className={cn(
              "space-y-1 pl-5 marker:text-muted-foreground",
              block.ordered ? "list-decimal" : "list-disc",
            )}
          >
            {block.items.map((item, itemIndex) => (
              <li key={itemIndex} className="pl-0.5">
                <Spans spans={item} />
              </li>
            ))}
          </List>
        );
      })}
    </div>
  );
}

function Spans({ spans }: { spans: Span[] }) {
  return spans.map((span, index) =>
    span.bold ? (
      <strong key={index} className="font-semibold text-foreground">
        {span.text}
      </strong>
    ) : (
      <span key={index}>{span.text}</span>
    ),
  );
}
