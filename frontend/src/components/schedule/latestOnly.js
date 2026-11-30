// Returns run(request, apply): apply the result only if no later run() has
// started since, so a slow older reload cannot overwrite a newer one.
export function latestOnly() {
    let newest = 0;
    return async (request, apply) => {
        const mine = ++newest;
        const value = await request;
        if (mine === newest) apply(value);
    };
}
