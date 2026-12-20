import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center justify-center rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium tracking-wide w-fit whitespace-nowrap shrink-0 transition-colors duration-150 [&>svg]:size-3 gap-1",
  {
    variants: {
      variant: {
        default:     "border-signal/30 bg-signal-muted text-signal",
        secondary:   "border-transparent bg-secondary text-secondary-foreground",
        destructive: "border-destructive/25 bg-destructive/10 text-destructive",
        outline:     "border-border text-foreground",
        success:     "border-success/25 bg-success/10 text-success",
        warning:     "border-warning/25 bg-warning/10 text-warning",
        muted:       "border-transparent bg-muted text-muted-foreground",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export interface BadgeProps
  extends React.ComponentProps<"span">,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { badgeVariants };
