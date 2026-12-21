import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";
const styles = cva("inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 disabled:pointer-events-none disabled:opacity-50", { variants: { variant: { primary: "bg-teal-400 text-slate-950 hover:bg-teal-300", outline: "border border-slate-600 bg-transparent text-slate-200 hover:bg-slate-800", ghost: "text-slate-400 hover:bg-slate-800 hover:text-slate-100" }, size: { default: "h-10 px-4", icon: "h-9 w-9" } }, defaultVariants: { variant: "primary", size: "default" } });
export function Button({ className, variant, size, asChild = false, ...props }: React.ComponentProps<"button"> & VariantProps<typeof styles> & { asChild?: boolean }) { const Comp = asChild ? Slot : "button"; return <Comp className={cn(styles({ variant, size }), className)} {...props} />; }
