# Decode only strings, literal booleans, arrays and mappings. Never construct Ruby objects
# from YAML tags. Avoid YAML 1.1 conversion of the GitHub Actions key "on" to true.
require "psych"
require "json"

def decode(node)
  raise "anchor or tag" if node.anchor || node.tag
  case node
  when Psych::Nodes::Scalar
    return node.value == "true" if node.plain && %w[true false].include?(node.value)
    node.value
  when Psych::Nodes::Mapping
    result = {}
    node.children.each_slice(2) do |key, value|
      name = decode(key)
      raise "invalid or duplicate key" unless name.is_a?(String) && !result.key?(name)
      result[name] = decode(value)
    end
    result
  when Psych::Nodes::Sequence
    node.children.map { |child| decode(child) }
  else
    raise "unsupported node"
  end
end

doc = Psych.parse_stream(STDIN.read)
raise "expected one YAML document" unless doc.children.size == 1
puts JSON.generate(decode(doc.children.first.root))
