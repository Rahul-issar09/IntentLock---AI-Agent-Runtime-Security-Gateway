import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";
export function Card({ className, ...props }: ComponentProps<"div">) { return <div className={cn("rounded-lg border border-slate-700/70 bg-[#172533]",className)} {...props} />; }
