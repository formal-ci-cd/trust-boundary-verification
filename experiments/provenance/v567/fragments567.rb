# Restrict to scalar strings in the documents already accepted by the frozen v563 reader.
require 'psych'
require 'digest'
require 'json'

def parse(node)
  case node
  when Psych::Nodes::Mapping
    node.children.each_slice(2).map { |k,v| [k.value,parse(v)] }.to_h
  when Psych::Nodes::Sequence
    node.children.map { |v| parse(v) }
  when Psych::Nodes::Scalar
    node.value
  else
    raise ArgumentError
  end
end

def fragments(params)
  path,sha,sites,side=params
  raw=File.binread(path)
  raise 'SHA' unless Digest::SHA256.hexdigest(raw)==sha
  jobs=parse(Psych.parse_stream(raw).children.fetch(0).root).fetch('jobs')
  sites.map do |j,i,literal|
    step=jobs.fetch(j).fetch('steps').fetch(i)
    recipe=side==0 ? 'upload' : 'download'
    raise 'site' unless step.fetch('uses').match?(/\Aactions\/#{recipe}-artifact@[^\s]+\z/i)
    w=step.fetch('with',{})
    next nil if side==1 && (w.key?('pattern') || w.key?('artifact-ids'))
    s=w['name']
    if literal
      raise 'literal' unless literal==s
      next ['exact',literal,literal]
    end
    next nil unless s.is_a?(String)
    m=/\A([A-Za-z0-9_.-]*)\$\{\{[^{}]+\}\}([A-Za-z0-9_.-]*)\z/.match(s)
    next nil unless m && !(m[1].empty? && m[2].empty?)
    ['hole',m[1],m[2]]
  end
end
puts JSON.generate(JSON.parse(STDIN.read).map { |a,b| [fragments(a),fragments(b)] })
