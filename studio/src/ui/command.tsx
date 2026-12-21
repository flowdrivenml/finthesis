// Adapted from shadcn/ui's new-york Command and CommandDialog (MIT, see LICENSE.md).
import type { ComponentProps } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Command as Primitive } from "cmdk";
import { Search, X } from "lucide-react";

export function CommandDialog({
  children,
  ...props
}: ComponentProps<typeof Dialog.Root>) {
  return (
    <Dialog.Root {...props}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="palette panel">
          <Dialog.Title className="sr-only">Command palette</Dialog.Title>
          <Dialog.Description className="sr-only">
            Open a workspace, research project or workflow. Actions still
            require review.
          </Dialog.Description>
          <Primitive
            data-slot="command"
            loop
            className="flex flex-col overflow-hidden"
          >
            <div data-slot="command-input-wrapper" className="row pad">
              <Search />
              <Primitive.Input
                data-slot="command-input"
                className="flex-1 min-w-0"
                placeholder="Find a workspace or action…"
              />
              <Dialog.Close aria-label="Close palette">
                <X />
              </Dialog.Close>
            </div>
            <Primitive.List data-slot="command-list">
              <Primitive.Empty className="pad">
                No matching workspaces or actions
              </Primitive.Empty>
              {children}
            </Primitive.List>
          </Primitive>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
export const CommandGroup = Primitive.Group;
export const CommandItem = Primitive.Item;
