# Inspect nodes without constructing objects, running a shell or expanding expressions.
require "psych"
require "json"
def mapping(x)
  return {} unless x.is_a?(Psych::Nodes::Mapping)
  x.children.each_slice(2).to_h { |k, v| [k.is_a?(Psych::Nodes::Scalar) ? k.value : nil, v] }
end
ARGF.each_line do |line|
  job = JSON.parse(line)
  nodes = {}
  y = Psych.parse(File.binread(job["path"])).root
  mapping(mapping(y)["jobs"]).each do |k, item|
    steps = mapping(item)["steps"]
    next unless steps.is_a?(Psych::Nodes::Sequence)
    rows = steps.children.map do |node|
      fields = mapping(node)
      values = mapping(fields["with"]).values
      values << fields["run"]
      values.grep(Psych::Nodes::Scalar).map(&:value)
    end
    steps.children.each_with_index do |node,i|
      next unless node.is_a?(Psych::Nodes::Mapping)
      tail = rows.drop(i+1)
      nodes["jobs.#{k}.steps[#{i}]"] = [tail.size,tail.flatten]
    end
  end
  puts JSON.generate(nodes)
end
