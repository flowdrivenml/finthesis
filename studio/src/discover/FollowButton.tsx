import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post } from "../api";
import { useDiscovery } from "./context";
import { describeError, type Schema } from "./model";

type Item = Schema["SpecializationSummary"];

/** Following asks Discover to search what is missing; unfollowing asks nothing. */
export function FollowButton({ item }: { item: Item }) {
  const { changed, tools } = useDiscovery();
  const client = useQueryClient();
  const follow = useMutation({
    mutationFn: async () => {
      const following = !item.following;
      await post(`/discover/specializations/${item.id}/following`, {
        following,
      });
      if (following)
        client.setQueryData(
          ["discover", "sync"],
          await post<Schema["SyncStatus"]>("/discover/sync", {
            mode: "stale",
            categories: item.sections.flatMap((section) => section.categories),
            tools,
          }),
        );
    },
    onSettled: () => changed(),
  });
  return (
    <span className="dc-follow">
      <button
        type="button"
        aria-pressed={item.following}
        aria-label={(item.following ? "Unfollow " : "Follow ") + item.label}
        disabled={follow.isPending}
        onClick={() => follow.mutate()}
      >
        {item.following ? "Following" : "Follow"}
      </button>
      {follow.error && <span role="alert">{describeError(follow.error)}</span>}
    </span>
  );
}
