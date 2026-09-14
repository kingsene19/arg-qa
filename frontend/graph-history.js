/* Query scopes are versioned independently from historical graph previews. */
class GraphHistory {
  constructor() { this.versions = []; }
  push(nodeIds, label) {
    this.versions.push({node_ids: nodeIds === null ? null : [...nodeIds], label});
    if (this.versions.length > 100) this.versions.shift();
  }
  previous() { return this.versions.at(-1) || null; }
  pop() { return this.versions.pop() || null; }
  export() { return structuredClone(this.versions); }
  restore(versions) {
    if (!Array.isArray(versions) || versions.length > 100 || versions.some(version =>
      !version || typeof version.label !== "string" || version.label.length > 200 ||
      (version.node_ids !== null && (!Array.isArray(version.node_ids) || version.node_ids.length > 100000 ||
       !version.node_ids.every(id => typeof id === "string"))))) {
      throw new Error("Invalid graph rollback history.");
    }
    this.versions = structuredClone(versions);
  }
}
if (typeof module !== "undefined") module.exports = {GraphHistory};
