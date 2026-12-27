// No expected results, trap labels or model parameters cross into V8.
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";

const bytes = readFileSync(process.argv[2]);
const actions = JSON.parse(readFileSync(0, "utf8"));
const record = {
    sha256: createHash("sha256").update(bytes).digest("hex"),
    node: process.version, v8: process.versions.v8,
    calls: [], errors: [], starts: [],
};

function classify(error) {
    if (!(error instanceof WebAssembly.RuntimeError)) throw error;
    switch (error.message) {
        case "memory access out of bounds":
        case "array element access out of bounds":
            return "bounds";
        case "unreachable":
            return "unreachable";
        case "dereferencing a null pointer":
            return "null";
        default:
            throw error;
    }
}

function i32(x) {
    if (!Number.isInteger(x) || (x | 0) !== x) throw new TypeError("invalid i32: " + x);
    return x;
}

let ordinal = 0;
try {
    const module = new WebAssembly.Module(bytes);
    const pair = [null, null];
    let active = null;
    function start(i) {
        const row = {ordinal, instance: i, ok: false};
        record.starts.push(row);
        pair[i] = null;
        pair[i] = new WebAssembly.Instance(module, {env: {
            phase(value) {
                if (active?.instance !== i) throw new Error("out-of-instance phase");
                active.phase.push(i32(value));
            },
        }});
        row.ok = true;
    }
    if (actions[0].name !== "@startfail") {
        start(0);
        start(1);
    }
    for (const {instance: i, name, args} of actions) {
        ordinal++;
        active = {instance: i, name, args, result: [], trap: "", phase: [], globals: {}};
        try {
            if (name === "@rebuild" || name === "@startfail") {
                start(i);
            } else {
                const fn = pair[i].exports[name];
                if (fn.length !== args.length) throw new TypeError("wrong arity: " + name);
                const value = fn(...args.map(i32));
                if (value !== undefined) active.result = [i32(value)];
            }
        } catch (error) {
            record.errors.push({ordinal, instance: i, message: String(error),
                                frame: error.stack?.split("\n")[1]?.trim()});
            active.trap = classify(error);
        }
        for (const [key, value] of Object.entries(pair[i]?.exports ?? {})) {
            if (value instanceof WebAssembly.Global) active.globals[key] = i32(value.value);
        }
        record.calls.push(active);
        active = null;
    }
} catch (error) {
    record.failure = {ordinal, error: error.stack};
    process.exitCode = 1;
}
process.stdout.write(JSON.stringify(record) + "\n");
